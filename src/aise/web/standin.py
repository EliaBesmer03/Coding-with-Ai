"""Stand-in phase agents for `aise serve --stand-in` until the phase modules exist.

They write small fixed artefacts (with trace tags) so the whole UI can be exercised; the UI
shows a banner whenever they are in use.
"""

from aise.store import FileChange
from aise.store.errors import NothingToCommitError
from aise.workflow import Phase, PhaseAgent, PhaseContext, PhaseOutcome

ARTEFACTS: dict[Phase, tuple[str, str]] = {
    Phase.REQUIREMENTS: (
        "requirements.md",
        "---\nproject: demo\nversion: 1\n---\n\n## REQ-1 · Add a task\n- type: functional\n"
        "- priority: must\n\nAs a user I want to add a task with a title.\n\n**Acceptance**\n"
        "- An empty title is rejected\n",
    ),
    Phase.DESIGN: (
        "design/class.mmd",
        "classDiagram\n  class Task {\n    +title: str\n  }\n  %% @trace Task -> REQ-1\n",
    ),
    Phase.CODE: (
        "src/app/task.py",
        "# @trace -> class:Task\nclass Task:\n    def __init__(self, title: str) -> None:\n"
        "        if not title.strip():\n            raise ValueError('empty title')\n"
        "        self.title = title\n",
    ),
    Phase.TESTS: (
        "tests/test_task.py",
        "import pytest\n\nfrom app.task import Task\n\n\n# @trace -> REQ-1\n"
        "def test_empty_title_is_rejected() -> None:\n    with pytest.raises(ValueError):\n"
        "        Task('  ')\n",
    ),
    Phase.DEPLOYMENT: ("deploy/Dockerfile", "FROM python:3.12-slim\nCOPY src/ /app/src/\n"),
}


class StandInAgent:
    def __init__(self, phase: Phase) -> None:
        self.phase = phase

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return self._write(ctx, "", f"Stand-in {self.phase} agent wrote a fixed draft.")

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        summary = f"Stand-in {self.phase} agent noted: {instruction}"
        if self.phase is Phase.REQUIREMENTS:  # keep requirements.md valid: add a criterion
            doc = ctx.workspace.requirements()
            doc.requirements[0].acceptance.append(" ".join(instruction.split()))
            commit = ctx.workspace.save_requirements(doc, ctx.author, summary)
            return PhaseOutcome(summary=summary, commit=commit)
        marker = "%%" if self.phase is Phase.DESIGN else "#"
        flat = " ".join(instruction.split())
        return self._write(ctx, f"{marker} revision: {flat}\n", summary)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        return f"(stand-in {self.phase} agent) I would explain: {message}"

    def _write(self, ctx: PhaseContext, extra: str, summary: str) -> PhaseOutcome:
        path, content = ARTEFACTS[self.phase]
        current = ctx.workspace.read(path) if (ctx.workspace.root / path).exists() else content
        try:
            commit = ctx.workspace.save(
                [FileChange(path=path, content=current + extra)], ctx.author, summary
            )
        except NothingToCommitError:
            commit = None  # e.g. re-drafting an unchanged artefact
        return PhaseOutcome(summary=summary, commit=commit)


def stand_in_agents() -> dict[Phase, PhaseAgent]:
    return {phase: StandInAgent(phase) for phase in Phase}
