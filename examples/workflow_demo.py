"""workflow in action with stand-in phase agents and a scripted orchestrator (no LLM needed).

Run from the project root:  uv run python examples/workflow_demo.py
Walks requirements → design → code with developer approvals, then asks the orchestrator
for a change, and shows which phases became stale and the resulting git history.
"""

import asyncio
import json
import tempfile
from pathlib import Path

from aise.core import Completion, Message, ScriptedLLM, ToolCall
from aise.store import Author, FileChange
from aise.workflow import Phase, PhaseContext, PhaseOutcome, Workflow

DEVELOPER = Author(kind="developer", name="Demo Developer", email="dev@example.org")

ARTEFACTS = {
    Phase.REQUIREMENTS: (
        "requirements.md",
        "---\nproject: todo\nversion: 1\n---\n\n## REQ-1 · Add a task\n"
        "- type: functional\n- priority: must\n",
    ),
    Phase.DESIGN: ("design/class.mmd", "classDiagram\n  class Task\n  %% @trace Task -> REQ-1\n"),
    Phase.CODE: ("src/todo/task.py", "# @trace -> class:Task\nclass Task:\n    title: str\n"),
    Phase.TESTS: ("tests/test_task.py", "# @trace -> REQ-1\ndef test_task() -> None: ...\n"),
    Phase.DEPLOYMENT: ("deploy/Dockerfile", "FROM python:3.12-slim\n"),
}


class StandInAgent:
    """Writes a fixed artefact; a revision appends the instruction as a comment."""

    def __init__(self, phase: Phase) -> None:
        self.phase = phase

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return self._write(ctx, "", f"Drafted {self.phase}")

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        marker = "%%" if self.phase is Phase.DESIGN else "#"
        return self._write(ctx, f"{marker} {instruction}\n", f"Revised {self.phase}: {instruction}")

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        return f"The {self.phase} agent would explain: {message}"

    def _write(self, ctx: PhaseContext, extra: str, summary: str) -> PhaseOutcome:
        path, content = ARTEFACTS[self.phase]
        commit = ctx.workspace.save(
            [FileChange(path=path, content=content + extra)], ctx.author, summary
        )
        return PhaseOutcome(summary=summary, commit=commit)


def scripted_orchestrator() -> ScriptedLLM:
    change = ToolCall(
        id="c1",
        name="change_phase",
        arguments=json.dumps({"phase": "requirements", "instruction": "Tasks get a due date"}),
    )
    return ScriptedLLM(
        [
            Completion(message=Message(role="assistant", tool_calls=[change]), model="demo"),
            Completion(
                message=Message(
                    role="assistant",
                    content="The requirements agent added a due date; design and code are stale.",
                ),
                model="demo",
            ),
        ]
    )


def print_status(workflow: Workflow) -> None:
    for phase, state in workflow.status().phases.items():
        extra = f"  (stale: {state.stale_reason.phase} changed)" if state.stale_reason else ""
        print(f"  {phase:<13} {state.status}{extra}")


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        workflow = Workflow.create(
            Path(tmp) / "todo",
            name="Todo",
            description="A small todo app",
            agents={phase: StandInAgent(phase) for phase in Phase},
            llm=scripted_orchestrator(),
            developer=DEVELOPER,
        )
        workflow.subscribe(
            lambda e: (
                print(f"  [event] {e.kind} {e.phase or ''} {e.payload.get('status', '')}")
                if e.kind in ("phase", "stale")
                else None
            )
        )
        for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
            print(f"== {phase}: start, then the developer approves")
            await workflow.start(phase)
            await workflow.approve(phase)

        print("== developer chats: 'Tasks need a due date'")
        reply = await workflow.chat("Tasks need a due date")
        print(f"  orchestrator: {reply.text}\n  actions: {reply.actions}")

        print("== status")
        print_status(workflow)
        print("== git history (newest first)")
        for commit in workflow.workspace.history(limit=12):
            print(f"  {commit.sha[:7]}  {commit.author.name:<20} {commit.reason}")


if __name__ == "__main__":
    asyncio.run(main())
