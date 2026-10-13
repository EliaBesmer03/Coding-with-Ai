"""Deterministic LLM double for tests: replays scripted completions and records every call."""

from dataclasses import dataclass

from aise.core.types import Completion, Message, ModelRole, ToolSpec


@dataclass
class RecordedCall:
    role: ModelRole
    messages: list[Message]
    tools: list[ToolSpec] | None


class ScriptedLLM:
    def __init__(self, script: list[Completion]) -> None:
        self._script = list(script)
        self.calls: list[RecordedCall] = []

    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion:
        self.calls.append(RecordedCall(role=role, messages=list(messages), tools=tools))
        assert self._script, f"ScriptedLLM exhausted after {len(self.calls) - 1} completions"
        return self._script.pop(0)
