from pathlib import Path

from aise.core import ScriptedLLM
from aise.phases.requirements import (
    Analysis,
    Draft,
    Finding,
    RequirementDraft,
    RequirementsAgent,
    Review,
)

from .conftest import context, says


def requirement(title: str, description: str = "", source: str | None = None) -> RequirementDraft:
    return RequirementDraft(
        title=title,
        type="functional",
        priority="must",
        description=description,
        source=source,
        acceptance=[f"{title} is visible in the list"],
    )


VAGUE = Draft(requirements=[requirement("Add a task", "Adding is fast.", source="add tasks")])
IMPROVED = Draft(
    requirements=[
        requirement("Add a task", "Adding takes at most 2 clicks.", source="add tasks"),
        requirement("Delete a task", source="delete them"),
    ]
)
MISSING_DELETE = Finding(rule="critic", message="Deleting tasks is not covered", severity="error")


async def test_findings_from_checks_and_critic_reach_the_writer_once(tmp_path: Path) -> None:
    llm = ScriptedLLM(
        [says(Analysis()), says(VAGUE), says(Review(findings=[MISSING_DELETE])), says(IMPROVED)]
    )
    ctx = context(tmp_path, llm)

    outcome = await RequirementsAgent().draft(ctx)

    second_writer_task = llm.calls[3].messages[-1].content or ""
    assert "vague-term" in second_writer_task
    assert "Deleting tasks is not covered" in second_writer_task
    assert "Adding is fast." in second_writer_task  # the first draft is shown to the writer
    doc = ctx.workspace.requirements()
    assert [r.title for r in doc.requirements] == ["Add a task", "Delete a task"]
    assert [r.id for r in doc.requirements] == ["REQ-1", "REQ-2"]
    assert outcome.commit is not None
    assert "remaining" not in outcome.summary


async def test_a_clean_draft_needs_no_second_writer_call(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(Analysis()), says(IMPROVED), says(Review())])
    ctx = context(tmp_path, llm)

    await RequirementsAgent().draft(ctx)

    assert len(llm.calls) == 3


async def test_the_critic_sees_the_draft_and_the_description(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(Analysis()), says(IMPROVED), says(Review())])
    ctx = context(tmp_path, llm)

    await RequirementsAgent().draft(ctx)

    critic_task = llm.calls[2].messages[-1].content or ""
    assert "REQ-2 · Delete a task" in critic_task
    assert ctx.workspace.info.description in critic_task


async def test_findings_left_after_the_round_are_reported(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(Analysis()), says(VAGUE), says(Review()), says(VAGUE)])
    ctx = context(tmp_path, llm)

    outcome = await RequirementsAgent().draft(ctx)

    assert "1 issue remaining" in outcome.summary
    assert "vague-term (REQ-1)" in outcome.summary
    assert outcome.commit is not None  # shown, not blocking
