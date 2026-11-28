"""P7 change propagation in a real workflow (stand-in phase agents, scripted intake)."""

from pathlib import Path

import pytest

from aise.phases.maintenance import propagation
from aise.phases.maintenance.changes import load_changes
from aise.web.standin import StandInAgent
from aise.workflow import GateError, Phase, Status
from tests.phases.deployment.conftest import approved_workflow, reply

REQUIREMENT = {
    "kind": "requirement",
    "category": "additive",
    "version_impact": "minor",
    "rationale": "A new capability for users.",
    "earliest_phase": "requirements",
    "instructions": {"requirements": "Add REQ-5: tasks can have a due date."},
}
BUG = {
    "kind": "bug",
    "category": "corrective",
    "version_impact": "patch",
    "rationale": "REQ-1 says empty titles are rejected.",
    "earliest_phase": "tests",
    "reproduction": {
        "steps": "todo add '   '",
        "expected": "an error, nothing stored (REQ-1)",
        "observed": "a task with a blank title is stored",
    },
}


def workflow_with(tmp_path: Path, *intakes: dict):  # type: ignore[no-untyped-def,type-arg]
    workflow, llm, _ = approved_workflow(
        tmp_path,
        "todo-cli",
        [reply(i) for i in intakes],
        agents={Phase.DEPLOYMENT: StandInAgent(Phase.DEPLOYMENT)},
    )
    workflow.state.phases[Phase.DEPLOYMENT].status = Status.APPROVED
    return workflow, llm


async def run_until_done(workflow, change_id: str) -> list[str]:  # type: ignore[no-untyped-def]
    """Continue, approve whatever P7 waits for, until the change is done."""
    messages = []
    for _ in range(20):
        change, message = await propagation.continue_change(workflow)
        messages.append(message)
        if change.status == "done":
            return messages
        if message.startswith("Review and approve"):
            phase = Phase(message.split()[3])
            await workflow.approve(phase)
    raise AssertionError(messages)


async def test_requirement_change_walks_every_phase_with_approvals(tmp_path: Path) -> None:
    workflow, llm = workflow_with(tmp_path, REQUIREMENT)
    change = await propagation.start_change(workflow, "Tasks should have a due date.")
    assert (change.id, change.kind, change.category, change.version_impact) == (
        "CHG-1",
        "requirement",
        "additive",
        "minor",
    )
    assert list(change.instructions) == ["requirements", "design", "code", "tests", "deployment"]
    prompt = llm.calls[0].messages[-1].content or ""
    assert "REQ-1" in prompt and "TaskService" in prompt and "due date" in prompt

    change, _message = await propagation.continue_change(workflow)
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    _, waiting = await propagation.continue_change(workflow)
    assert waiting == "Review and approve requirements before the next step."

    await run_until_done(workflow, change.id)
    final = load_changes(workflow.workspace)[-1]
    assert final.status == "done" and final.end_sha is not None
    assert [s.phase for s in final.steps] == [
        "requirements",
        "design",
        "code",
        "tests",
        "deployment",
    ]
    assert all(s.status is Status.APPROVED for s in workflow.status().phases.values())
    assert len(llm.calls) == 1  # only the intake used a model

    report = propagation.report(workflow)
    files = {p.phase: p.files for p in report.phases}
    assert files["requirements"] == ["requirements.md"]
    assert "design/class.mmd" in files["design"] and files["deployment"] == ["deploy/Dockerfile"]
    assert "REQ-1" in {i for p in report.phases for i in p.trace_ids}
    assert report.drift_after is not None


async def test_only_one_open_change(tmp_path: Path) -> None:
    workflow, _ = workflow_with(tmp_path, REQUIREMENT)
    await propagation.start_change(workflow, "Tasks should have a due date.")
    with pytest.raises(GateError, match="still open"):
        await propagation.start_change(workflow, "Another change.")
    abandoned = await propagation.abandon_change(workflow)
    assert abandoned.status == "abandoned"


async def test_questions_block_until_answered(tmp_path: Path) -> None:
    unclear = {**REQUIREMENT, "questions": ["Should overdue tasks be highlighted?"]}
    workflow, _ = workflow_with(tmp_path, unclear, REQUIREMENT)
    change = await propagation.start_change(workflow, "Due dates.")
    assert change.status == "needs_input"
    _, message = await propagation.continue_change(workflow)
    assert message.startswith("Answer the open questions")
    change = await propagation.answer_change(workflow, "No highlighting.")
    assert change.status == "open" and "No highlighting." in change.text


async def test_bug_without_reproduction_asks(tmp_path: Path) -> None:
    vague = {**BUG, "reproduction": None}
    workflow, _ = workflow_with(tmp_path, vague)
    change = await propagation.start_change(workflow, "Adding sometimes breaks.")
    assert change.status == "needs_input" and change.questions


async def test_bug_needs_a_failing_regression_test_before_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow, _ = workflow_with(tmp_path, BUG)
    change = await propagation.start_change(workflow, "Blank titles are accepted.")
    assert change.kind == "bug" and "FAILS on the current code" in change.instructions["tests"]
    assert [s.phase for s in propagation.plan(change)] == ["tests", "code", "tests", "deployment"]

    await propagation.continue_change(workflow)  # regression test step
    monkeypatch.setattr(propagation, "_failing_tests", lambda _: None)
    _, message = await propagation.continue_change(workflow)
    assert "Run the tests" in message
    monkeypatch.setattr(propagation, "_failing_tests", lambda _: [])
    _, message = await propagation.continue_change(workflow)
    assert "bug is not reproduced" in message

    failing = ["tests/test_task.py::test_blank_title_rejected: AssertionError: stored"]
    monkeypatch.setattr(propagation, "_failing_tests", lambda _: failing)
    await propagation.continue_change(workflow)  # the fix goes to the code phase
    code_request = workflow.conversations.entries(Phase.CODE)[-2].content
    assert "test_blank_title_rejected" in code_request and "without weakening" in code_request

    await run_until_done(workflow, change.id)
    final = load_changes(workflow.workspace)[-1]
    assert [s.phase for s in final.steps] == ["tests", "code", "tests", "deployment"]
    assert final.steps[2].action == "Run all tests"


async def test_a_phase_updated_in_its_own_tab_is_recorded_not_called_unaffected(
    tmp_path: Path,
) -> None:
    """Found in the habit-tracker walkthrough: code, tests and deployment of CHG-1 were updated
    with the buttons in their own tabs (42 files changed) and approved; Continue then recorded
    all three as 'unaffected: still approved', so the change report hid the actual work."""
    workflow, _ = workflow_with(tmp_path, REQUIREMENT)
    change = await propagation.start_change(workflow, "Tasks should have a due date.")
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):
        await propagation.continue_change(workflow)
        await workflow.approve(phase)
    outside = await workflow.revise(Phase.CODE, "Add the due date to Task.")
    await workflow.approve(Phase.CODE)
    assert outside.commit is not None

    _, message = await propagation.continue_change(workflow)
    step = load_changes(workflow.workspace)[-1].steps[-1]

    assert step.phase == "code"
    assert "unaffected" not in step.outcome
    assert "updated in the code tab" in step.outcome
    assert step.commit is not None
    assert "unaffected" not in message
    assert change.id in message


async def test_only_commits_to_the_phase_since_the_change_started_count(tmp_path: Path) -> None:
    workflow, _ = workflow_with(tmp_path, REQUIREMENT)
    change = await propagation.start_change(workflow, "Tasks should have a due date.")
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):  # revised, but not code commits
        await propagation.continue_change(workflow)
        await workflow.approve(phase)

    before = propagation.phase_commits_since(workflow, change.start_sha, Phase.CODE)
    await workflow.revise(Phase.CODE, "Add the due date to Task.")
    after = propagation.phase_commits_since(workflow, change.start_sha, Phase.CODE)

    assert before == []
    assert [item.files for item in after] == [["src/app/task.py"]]
