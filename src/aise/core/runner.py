import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from aise.core.errors import MaxStepsExceededError, StructuredOutputError
from aise.core.events import redact_secrets
from aise.core.prompts import PromptLibrary
from aise.core.structured import extract_json, repair_instruction, schema_instruction
from aise.core.tools import execute_tool_call
from aise.core.types import (
    AgentEvent,
    AgentResult,
    AgentSpec,
    EventKind,
    EventSink,
    LLMClient,
    Message,
    StepUsage,
)

T = TypeVar("T")


class AgentRunner:
    """Runs an agent: system prompt + task → model → final answer, reporting each step."""

    def __init__(
        self,
        llm: LLMClient,
        events: EventSink | None = None,
        prompts: PromptLibrary | None = None,
        repair_retries: int = 2,
        parallel_calls: int = 4,
    ) -> None:
        self._llm = llm
        self._events = events
        self._prompts = prompts or PromptLibrary()
        self._repair_retries = repair_retries
        self._parallel = asyncio.Semaphore(max(1, parallel_calls))

    async def gather(self, calls: Iterable[Awaitable[T]]) -> list[T]:
        """Run independent calls concurrently (at most `parallel_calls` at a time) and return
        their results in input order. The first failure cancels the calls still running."""

        async def bounded(call: Awaitable[T]) -> T:
            async with self._parallel:
                return await call

        tasks = [asyncio.ensure_future(bounded(call)) for call in calls]
        try:
            return list(await asyncio.gather(*tasks))
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    async def run(
        self,
        agent: AgentSpec,
        task: str,
        history: list[Message] | None = None,
        **prompt_vars: str,
    ) -> AgentResult:
        messages = self._initial_messages(agent, task, history, prompt_vars)
        run_id = uuid4().hex
        emit = self._emitter(run_id, agent.name)
        steps: list[StepUsage] = []
        emit("start", task=task)

        with _reporting_errors(emit):
            output = await self._loop(agent, messages, emit, steps)
        result = AgentResult(run_id=run_id, output=output, messages=messages, steps=steps)
        emit(
            "finish",
            output=output,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        )
        return result

    async def run_structured[T: BaseModel](
        self,
        agent: AgentSpec,
        task: str,
        output: type[T],
        history: list[Message] | None = None,
        **prompt_vars: str,
    ) -> T:
        """Like `run`, but the final answer must validate as `output`; invalid answers are
        sent back to the model with the validation error up to `repair_retries` times."""
        task_with_schema = f"{task}\n\n{schema_instruction(output)}"
        messages = self._initial_messages(agent, task_with_schema, history, prompt_vars)
        emit = self._emitter(uuid4().hex, agent.name)
        steps: list[StepUsage] = []
        emit("start", task=task)

        with _reporting_errors(emit):
            for attempt in range(self._repair_retries + 1):
                raw = await self._loop(agent, messages, emit, steps)
                try:
                    result = output.model_validate_json(extract_json(raw))
                except ValidationError as exc:
                    if attempt == self._repair_retries:
                        raise StructuredOutputError(agent.name, raw, str(exc)) from exc
                    messages.append(Message(role="user", content=repair_instruction(str(exc))))
                    continue
                emit(
                    "finish",
                    output=raw,
                    prompt_tokens=sum(s.prompt_tokens for s in steps),
                    completion_tokens=sum(s.completion_tokens for s in steps),
                )
                return result
        raise AssertionError("unreachable")

    def _initial_messages(
        self,
        agent: AgentSpec,
        task: str,
        history: list[Message] | None,
        prompt_vars: dict[str, str],
    ) -> list[Message]:
        return [
            Message(role="system", content=self._prompts.render(agent.prompt, prompt_vars)),
            *(history or []),
            Message(role="user", content=task),
        ]

    async def _loop(
        self,
        agent: AgentSpec,
        messages: list[Message],
        emit: Callable[..., None],
        steps: list[StepUsage],
    ) -> str:
        """Model ↔ tools until a plain answer; appends every turn to `messages` and
        one accounting entry per model call to `steps`."""
        tools = {tool.name: tool for tool in agent.tools}
        specs = [tool.spec() for tool in agent.tools] or None

        for step in range(1, agent.max_steps + 1):
            emit("model_call", role=agent.role, step=step)
            started = time.perf_counter()
            completion = await self._llm.complete(agent.role, messages, specs)
            steps.append(
                StepUsage(
                    model=completion.model,
                    prompt_tokens=completion.usage.prompt_tokens,
                    completion_tokens=completion.usage.completion_tokens,
                    duration_s=time.perf_counter() - started,
                )
            )
            for failed in completion.failed_attempts:
                emit(
                    "fallback",
                    from_model=failed.model,
                    to_model=completion.model,
                    reason=failed.reason,
                )
            answer = completion.message
            messages.append(answer)
            if answer.content or not answer.tool_calls:
                emit("message", content=answer.content, model=completion.model)

            if not answer.tool_calls:
                return answer.content or ""

            for call in answer.tool_calls:
                emit("tool_call", id=call.id, name=call.name, arguments=call.arguments)
                outcome = await execute_tool_call(tools, call)
                emit(
                    "tool_result",
                    id=call.id,
                    name=call.name,
                    ok=outcome.ok,
                    content=outcome.content,
                )
                messages.append(Message(role="tool", tool_call_id=call.id, content=outcome.content))

        raise MaxStepsExceededError(agent.name, agent.max_steps, messages)

    def _emitter(self, run_id: str, agent: str) -> Callable[..., None]:
        def emit(kind: EventKind, **payload: Any) -> None:
            if self._events is not None:
                event = AgentEvent(run_id=run_id, agent=agent, kind=kind, payload=payload)
                self._events(redact_secrets(event))

        return emit


@contextmanager
def _reporting_errors(emit: Callable[..., None]) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        emit("error", error=type(exc).__name__, message=str(exc))
        raise
