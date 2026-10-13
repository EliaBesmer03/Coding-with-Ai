from collections.abc import Callable
from typing import Any
from uuid import uuid4

from aise.core.types import (
    AgentEvent,
    AgentResult,
    AgentSpec,
    EventKind,
    EventSink,
    LLMClient,
    Message,
)


class AgentRunner:
    """Runs an agent: system prompt + task → model → final answer, reporting each step."""

    def __init__(self, llm: LLMClient, events: EventSink | None = None) -> None:
        self._llm = llm
        self._events = events

    async def run(
        self, agent: AgentSpec, task: str, history: list[Message] | None = None
    ) -> AgentResult:
        run_id = uuid4().hex
        emit = self._emitter(run_id, agent.name)
        messages = [
            Message(role="system", content=agent.prompt),
            *(history or []),
            Message(role="user", content=task),
        ]
        emit("start", task=task)

        emit("model_call", role=agent.role, step=1)
        completion = await self._llm.complete(agent.role, messages)
        for failed in completion.failed_attempts:
            emit(
                "fallback",
                from_model=failed.model,
                to_model=completion.model,
                reason=failed.reason,
            )
        answer = completion.message
        messages.append(answer)
        emit("message", content=answer.content, model=completion.model)

        output = answer.content or ""
        emit("finish", output=output)
        return AgentResult(run_id=run_id, output=output, messages=messages)

    def _emitter(self, run_id: str, agent: str) -> Callable[..., None]:
        def emit(kind: EventKind, **payload: Any) -> None:
            if self._events is not None:
                self._events(AgentEvent(run_id=run_id, agent=agent, kind=kind, payload=payload))

        return emit
