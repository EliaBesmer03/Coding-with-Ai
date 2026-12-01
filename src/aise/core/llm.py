"""LiteLLM-backed LLMClient: walks the role's model chain, retrying transient errors."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import litellm
from dotenv import find_dotenv, load_dotenv
from litellm.exceptions import (
    APIConnectionError,
    InternalServerError,
    RateLimitError,
    ServiceUnavailableError,
    Timeout,
)

from aise.core.config import DEFAULT_CONFIG_PATH, ModelsConfig, load_models_config
from aise.core.errors import ModelUnavailableError
from aise.core.prompts import PromptLibrary
from aise.core.runner import AgentRunner
from aise.core.types import (
    Attempt,
    Completion,
    EventSink,
    LLMClient,
    Message,
    ModelRole,
    ToolCall,
    ToolSpec,
    Usage,
)

CompletionFn = Callable[..., Awaitable[Any]]

# Worth another try on the same model (with backoff). Overloaded (503) and hanging (timeout)
# models are not retried: the client moves on and lets them cool down instead.
# Note: litellm's Timeout is not a subclass of its APIConnectionError.
RETRY_SAME_MODEL = (RateLimitError, APIConnectionError, InternalServerError)
MOVE_ON = (ServiceUnavailableError, Timeout)
LOCAL_PROVIDERS = ("ollama/", "ollama_chat/")


class LiteLLMClient:
    def __init__(
        self,
        config: ModelsConfig,
        completion_fn: CompletionFn | None = None,
        backoff_s: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._completion = completion_fn or litellm.acompletion
        self._backoff_s = backoff_s
        self._clock = clock
        self._cooling: dict[str, tuple[float, str]] = {}  # model → (until, why)

    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion:
        failed: list[Attempt] = []
        skipped: list[str] = []
        for model in self._config.chain(role):
            if not _has_credentials(model):
                failed.append(Attempt(model=model, reason="missing API key"))
                continue
            cooling = self._cooling.get(model)
            if cooling and self._clock() < cooling[0]:
                failed.append(Attempt(model=model, reason=f"cooling down after {cooling[1]}"))
                skipped.append(model)
                continue
            response = await self._try(model, messages, tools, failed, role)
            if response is not None:
                return _to_completion(response, model, failed)
        for model in skipped:  # everything else failed: give cooling models one more chance
            response = await self._try(model, messages, tools, failed, role)
            if response is not None:
                return _to_completion(response, model, failed)
        raise ModelUnavailableError(role, failed)

    async def _try(
        self,
        model: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        failed: list[Attempt],
        role: ModelRole | None = None,
    ) -> Any | None:
        try:
            response = await self._complete_with_retries(model, messages, tools, role)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            failed.append(Attempt(model=model, reason=reason))
            cooldown = self._config.limits.cooldown_s
            if cooldown > 0:
                self._cooling[model] = (self._clock() + cooldown, type(exc).__name__)
            return None
        self._cooling.pop(model, None)
        return response

    async def _complete_with_retries(
        self,
        model: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        role: ModelRole | None = None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            **self._config.params(model, role),
            "model": model,
            "messages": [_to_litellm_message(m) for m in messages],
            "timeout": self._config.limits.timeout_s,
        }
        if tools:
            kwargs["tools"] = [_to_litellm_tool(t) for t in tools]

        retries = self._config.limits.retries_per_model
        for attempt in range(retries + 1):
            try:
                return await asyncio.wait_for(
                    self._completion(**kwargs), timeout=self._config.limits.timeout_s
                )
            except TimeoutError as exc:
                raise Timeout(
                    f"model call exceeded {self._config.limits.timeout_s:.0f}s",
                    model=model,
                    llm_provider=model.split("/", 1)[0],
                ) from exc
            except RETRY_SAME_MODEL:
                if attempt == retries:
                    raise
                await asyncio.sleep(self._backoff_s * 2**attempt)
        raise AssertionError("unreachable")


def create_runner(
    config_path: Path = DEFAULT_CONFIG_PATH,
    events: EventSink | None = None,
    prompts: PromptLibrary | None = None,
    llm: LLMClient | None = None,
) -> AgentRunner:
    """Production wiring: keys from .env, model chains and limits from the config file.

    `llm` replaces the LiteLLM client (tests, demos) while keeping the rest of the wiring.
    """
    load_dotenv(find_dotenv(usecwd=True))  # the project's .env, wherever aise is installed
    config = load_models_config(config_path)
    return AgentRunner(
        llm or LiteLLMClient(config),
        events=events,
        prompts=prompts,
        repair_retries=config.limits.structured_repair_retries,
        parallel_calls=config.limits.parallel_calls,
    )


def _has_credentials(model: str) -> bool:
    if model.startswith(LOCAL_PROVIDERS):
        return True
    return bool(litellm.validate_environment(model)["keys_in_environment"])


def _to_litellm_message(message: Message) -> dict[str, Any]:
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    if message.tool_calls:
        return {
            "role": "assistant",
            "content": message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in message.tool_calls
            ],
        }
    return {"role": message.role, "content": message.content}


def _to_litellm_tool(tool: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def _to_completion(response: Any, model: str, failed: list[Attempt]) -> Completion:
    raw = response.choices[0].message
    tool_calls = [
        ToolCall(
            id=call.id or uuid4().hex,
            name=call.function.name,
            arguments=_arguments_as_json(call.function.arguments),
        )
        for call in raw.tool_calls or []
    ]
    usage = getattr(response, "usage", None)
    return Completion(
        message=Message(role="assistant", content=raw.content, tool_calls=tool_calls),
        model=model,
        usage=Usage(
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        ),
        failed_attempts=failed,
    )


def _arguments_as_json(arguments: Any) -> str:
    # some providers (e.g. Ollama) may hand back already-parsed arguments
    return arguments if isinstance(arguments, str) else json.dumps(arguments)
