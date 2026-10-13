from collections.abc import Callable
from typing import Any
from uuid import uuid4

from aise.core.errors import MaxStepsExceededError
from aise.core.prompts import PromptLibrary
from aise.core.tools import execute_tool_call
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

    def __init__(
        self,
        llm: LLMClient,
        events: EventSink | None = None,
        prompts: PromptLibrary | None = None,
    ) -> None:
        self._llm = llm
        self._events = events
        self._prompts = prompts or PromptLibrary()

    async def run(
        self,
        agent: AgentSpec,
        task: str,
        history: list[Message] | None = None,
        **prompt_vars: str,
    ) -> AgentResult:
        system_prompt = self._prompts.render(agent.prompt, prompt_vars)
        run_id = uuid4().hex
        emit = self._emitter(run_id, agent.name)
        messages = [
            Message(role="system", content=system_prompt),
            *(history or []),
            Message(role="user", content=task),
        ]
        tools = {tool.name: tool for tool in agent.tools}
        specs = [tool.spec() for tool in agent.tools] or None
        emit("start", task=task)

        for step in range(1, agent.max_steps + 1):
            emit("model_call", role=agent.role, step=step)
            completion = await self._llm.complete(agent.role, messages, specs)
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
                output = answer.content or ""
                emit("finish", output=output)
                return AgentResult(run_id=run_id, output=output, messages=messages)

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
                self._events(AgentEvent(run_id=run_id, agent=agent, kind=kind, payload=payload))

        return emit
