import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest

from aise.core import AgentRunner, Message, ScriptedLLM
from aise.store import Author, FileChange
from aise.workflow import Phase, PhaseAgent, PhaseContext, PhaseOutcome, Workflow

DEVELOPER = Author(kind="developer", name="Ada Lovelace", email="ada@example.org")

ARTEFACTS = {
    Phase.REQUIREMENTS: (
        "requirements.md",
        "---\nproject: todo\nversion: 1\n---\n\n## REQ-1 · Add a task\n"
        "- type: functional\n- priority: must\n",
    ),
    Phase.DESIGN: ("design/class.mmd", "classDiagram\n  class Task\n  %% @trace Task -> REQ-1\n"),
    Phase.CODE: ("src/todo/task.py", "# @trace -> class:Task\nclass Task:\n    pass\n"),
    Phase.TESTS: ("tests/test_task.py", "# @trace -> REQ-1\ndef test_task() -> None: ...\n"),
    Phase.DEPLOYMENT: ("deploy/Dockerfile", "FROM python:3.12-slim\n"),
}


class FakeAgent:
    """Writes this phase's artefact; records what it was called with."""

    def __init__(
        self,
        phase: Phase,
        questions: list[str] | None = None,
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.phase = phase
        self.questions = questions or []
        self.error = error
        self.gate = gate
        self.calls: list[tuple[str, list[Message], str | None]] = []
        self.revisions = 0

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return await self._work(ctx, "draft", None)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        self.revisions += 1
        return await self._work(ctx, "revise", instruction)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        self.calls.append(("discuss", list(ctx.conversation), message))
        return f"{self.phase} agent explains: {message}"

    async def _work(self, ctx: PhaseContext, op: str, instruction: str | None) -> PhaseOutcome:
        self.calls.append((op, list(ctx.conversation), instruction))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        path, content = ARTEFACTS[self.phase]
        if op == "revise":
            content += f"\n{'%%' if path.endswith('.mmd') else '#'} revision {self.revisions}\n"
        commit = ctx.workspace.save(
            [FileChange(path=path, content=content)], ctx.author, f"{op} {self.phase}"
        )
        questions, self.questions = self.questions, []  # ask only once
        return PhaseOutcome(
            summary=f"{op} of {self.phase} done", commit=commit, questions=questions
        )


def fake_agents(**overrides: FakeAgent) -> dict[Phase, FakeAgent]:
    agents = {phase: FakeAgent(phase) for phase in Phase}
    agents.update({Phase(name): agent for name, agent in overrides.items()})
    return agents


def make_workflow(
    tmp_path: Path, agents: Mapping[Phase, PhaseAgent], llm: ScriptedLLM | None = None
) -> Workflow:
    return Workflow.create(
        tmp_path / "todo",
        name="Todo",
        description="A small todo app",
        agents=agents,
        runner=AgentRunner(llm or ScriptedLLM([])),
        developer=DEVELOPER,
    )


@pytest.fixture
def agents() -> dict[Phase, FakeAgent]:
    return fake_agents()
