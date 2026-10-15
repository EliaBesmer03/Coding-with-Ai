"""LiteLLM-backed LLMClient: walks the role's model chain, retrying transient errors."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import litellm
from dotenv import load_dotenv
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

TRANSIENT_ERRORS = (
    RateLimitError,
    Timeout,  # not a subclass of litellm's APIConnectionError
    APIConnectionError,
    ServiceUnavailableError,
    InternalServerError,
)
LOCAL_PROVIDERS = ("ollama/", "ollama_chat/")


class LiteLLMClient:
    def __init__(
        self,
        config: ModelsConfig,
        completion_fn: CompletionFn | None = None,
        backoff_s: float = 1.0,
    ) -> None:
        self._config = config
        self._completion = completion_fn or litellm.acompletion
        self._backoff_s = backoff_s

    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion:
        failed: list[Attempt] = []
        for model in self._config.chain(role):
            if not _has_credentials(model):
                failed.append(Attempt(model=model, reason="missing API key"))
                continue
            try:
                response = await self._complete_with_retries(model, messages, tools)
            except Exception as exc:
                failed.append(Attempt(model=model, reason=f"{type(exc).__name__}: {exc}"))
                continue
            return _to_completion(response, model, failed)
        raise ModelUnavailableError(role, failed)

    async def _complete_with_retries(
        self, model: str, messages: list[Message], tools: list[ToolSpec] | None
    ) -> Any:
        kwargs: dict[str, Any] = {
            **self._config.params(model),
            "model": model,
            "messages": [_to_litellm_message(m) for m in messages],
            "timeout": self._config.limits.timeout_s,
        }
        if tools:
            kwargs["tools"] = [_to_litellm_tool(t) for t in tools]

        retries = self._config.limits.retries_per_model
        for attempt in range(retries + 1):
            try:
                return await self._completion(**kwargs)
            except TRANSIENT_ERRORS:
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
    load_dotenv()
    config = load_models_config(config_path)
    return AgentRunner(
        llm or LiteLLMClient(config),
        events=events,
        prompts=prompts,
        repair_retries=config.limits.structured_repair_retries,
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
