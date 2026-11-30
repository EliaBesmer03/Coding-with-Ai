from pathlib import Path
from typing import Literal

import pytest

from aise.adapters import TestExecutionError
from aise.core import ScriptedLLM
from aise.phases.testing import (
    CompletedExecution,
    ExecutionError,
    TestAgent,
    load_run_sequence,
)
from aise.phases.testing.diagnosis import DiagnosisDraft, DiagnosisOutput
from aise.workflow import PhaseContext, PhaseOutcome

from .test_agent_draft import context, says
from .test_sandbox_flow import RecordingAdapter, scripts


def unknown_diagnosis(*, evidence: str) -> DiagnosisOutput:
    return DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="unknown",
                explanation="The observed failure does not yet identify one root cause.",
                uncertainty="A product or test defect remains possible.",
                evidence=[evidence],
                owner="unknown",
                summary="Investigate the grouped failure.",
                action="Inspect the cited evidence and reproduce the failure.",
            )
        ]
    )


def test_diagnosis_draft_rejects_blocking_ref_outside_specification_gap() -> None:
    with pytest.raises(ValueError, match="blocking_ref may only be set"):
        DiagnosisDraft(
            group_id="GRP-1",
            classification="product_defect",
            explanation="The product returns the wrong value.",
            uncertainty="The exact path is not proven.",
            evidence=["failed: AssertionError"],
            owner="code",
            summary="Repair the product behaviour.",
            action="Correct the implementation.",
            blocking_ref="REQ-1",
        )


@pytest.mark.parametrize("stage", ["daemon", "image_build", "container_run", "report_parse"])
@pytest.mark.asyncio
async def test_typed_execution_failure_is_sanitized_persisted_and_recoverable(
    tmp_path: Path,
    stage: Literal["daemon", "image_build", "container_run", "report_parse"],
) -> None:
    adapter_error = TestExecutionError(stage, "safe failure\n" + "x" * 1000)
    adapter = RecordingAdapter(adapter_error)
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = adapter

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions
    sequence = load_run_sequence(ctx.workspace)
    execution = sequence.runs[0].execution
    assert isinstance(execution, ExecutionError)
    assert execution.stage == stage
    assert execution.error_type == "TestExecutionError"
    assert execution.message == adapter_error.safe_message
    assert 0 < len(execution.recovery) <= 512
    assert sequence.final_full_run_id is None
    [diagnosis] = sequence.runs[0].diagnoses
    assert diagnosis.classification == "environment"
    assert diagnosis.recommendation.owner == "environment"
    assert "Uncertainty:" in diagnosis.explanation


@pytest.mark.asyncio
async def test_related_failures_are_grouped_before_one_diagnostician_call(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    failed = report("failed")
    related = [
        item.model_copy(
            update={"outcome": "failed", "message": "AssertionError: task remained incomplete"}
        )
        for item in failed.tests[:2]
    ]
    failed = failed.model_copy(update={"tests": [*related, failed.tests[2]]})
    evidence = "failed: AssertionError: task remained incomplete"
    diagnosis = DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="product_defect",
                explanation="Both public flows observe the same incomplete state.",
                uncertainty="The shared implementation path is likely but not proven.",
                evidence=[evidence],
                owner="code",
                summary="Correct task completion in product code.",
                action="Repair the shared completion behavior and preserve both public contracts.",
                trace_refs=["REQ-2"],
            )
        ]
    )
    llm = ScriptedLLM([*scripts(), says(diagnosis)])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(failed)

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions
    assert len(llm.calls) == 8 and llm.calls[-1].role.value == "reasoning"
    sequence = load_run_sequence(ctx.workspace)
    [stored] = sequence.runs[0].diagnoses
    assert stored.nodeids == [item.nodeid for item in related]
    assert stored.recommendation.owner == "code"
    assert stored.recommendation.code_request is not None
    assert stored.recommendation.code_request.source_sha256 == sequence.runs[0].source_sha256
    assert stored.recommendation.code_request.diagnosis_ids == [stored.id]
    assert "Uncertainty:" in stored.explanation


@pytest.mark.asyncio
async def test_diagnostician_prompt_lists_permitted_trace_refs_per_group(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    failed = report("failed")
    evidence = "failed: AssertionError: task remained incomplete"
    related = [
        item.model_copy(
            update={"outcome": "failed", "message": "AssertionError: task remained incomplete"}
        )
        for item in failed.tests[:2]
    ]
    failed = failed.model_copy(update={"tests": [*related, failed.tests[2]]})
    llm = ScriptedLLM([*scripts(), says(unknown_diagnosis(evidence=evidence))])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(failed)

    await TestAgent().draft(ctx)

    diagnostic_prompt = "\n".join(message.content or "" for message in llm.calls[-1].messages)
    assert "Permitted trace references per failure group" in diagnostic_prompt
    assert '"GRP-1": [' in diagnostic_prompt
    assert "REQ-2" in diagnostic_prompt


@pytest.mark.asyncio
def assert_diagnosis_unavailable_but_run_preserved(
    ctx: PhaseContext, outcome: PhaseOutcome, *, forbidden: str
) -> None:
    """R2: a rejected diagnosis is never persisted, but the completed run always is."""
    assert outcome.commit is not None and outcome.questions
    assert "tests/aise-report.json" in outcome.commit.files
    [run] = load_run_sequence(ctx.workspace).runs
    assert isinstance(run.execution, CompletedExecution)
    assert run.execution.report.status == "failed"
    assert forbidden not in run.model_dump_json()
    [finding] = [item for item in run.findings if item.rule == "diagnosis-unavailable"]
    assert finding.severity == "warning"
    [placeholder] = run.diagnoses
    assert placeholder.classification == "unknown"
    assert placeholder.recommendation.owner == "unknown"
    assert placeholder.recommendation.code_request is None
    assert placeholder.nodeids == [case.nodeid for case in run.execution.report.failed()]


@pytest.mark.asyncio
async def test_diagnostician_cannot_invent_evidence_and_the_failed_run_is_still_persisted(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    diagnosis = unknown_diagnosis(evidence="invented secret evidence")
    llm = ScriptedLLM([*scripts(), says(diagnosis)])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report("failed"))

    outcome = await TestAgent().draft(ctx)

    # the invented quote is dropped and never persisted; the run keeps its real evidence
    assert outcome.commit is not None
    [run] = load_run_sequence(ctx.workspace).runs
    assert isinstance(run.execution, CompletedExecution)
    assert "invented secret" not in run.model_dump_json()
    [stored] = run.diagnoses
    assert stored.evidence == ["failed: failed"]


@pytest.mark.asyncio
async def test_mismatched_diagnosis_group_keeps_the_failed_run_as_honest_evidence(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    mismatched = unknown_diagnosis(evidence="failed: failed")
    mismatched.diagnoses[0].group_id = "GRP-404"
    ctx = context(tmp_path, ScriptedLLM([*scripts(), says(mismatched)]))
    ctx.adapter = RecordingAdapter(report("failed"))

    outcome = await TestAgent().draft(ctx)

    assert_diagnosis_unavailable_but_run_preserved(ctx, outcome, forbidden="GRP-404")


@pytest.mark.asyncio
async def test_diagnostician_cannot_assign_product_defect_to_test_phase(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    diagnosis = DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="product_defect",
                explanation="The implementation may violate the mapped behavior.",
                uncertainty="The cause has not been reproduced outside this test.",
                evidence=["failed: failed"],
                owner="tests",
                summary="Repair the product behavior.",
                action="Inspect the implementation behind the mapped scenario.",
            )
        ]
    )
    ctx = context(tmp_path, ScriptedLLM([*scripts(), says(diagnosis)]))
    ctx.adapter = RecordingAdapter(report("failed"))

    outcome = await TestAgent().draft(ctx)

    assert_diagnosis_unavailable_but_run_preserved(
        ctx, outcome, forbidden="Repair the product behavior."
    )


@pytest.mark.asyncio
async def test_failure_evidence_is_redacted_before_diagnostician_and_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .test_sandbox_flow import report

    secret = "sk-task12-secret-value"
    monkeypatch.setenv("TEST_MODEL_API_KEY", secret)
    failed = report("failed")
    failed_case = failed.tests[0].model_copy(update={"message": f"token={secret}"})
    failed = failed.model_copy(update={"tests": [failed_case, *failed.tests[1:]]})
    evidence = "failed: token=***"
    llm = ScriptedLLM([*scripts(), says(unknown_diagnosis(evidence=evidence))])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(failed)

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None
    diagnostic_prompt = "\n".join(message.content or "" for message in llm.calls[-1].messages)
    assert secret not in diagnostic_prompt
    stored_run = load_run_sequence(ctx.workspace).runs[0]
    assert secret not in stored_run.model_dump_json()
    [diagnosis] = stored_run.diagnoses
    assert diagnosis.evidence == [evidence]
    assert secret not in diagnosis.model_dump_json()


@pytest.mark.asyncio
async def test_a_module_that_fails_to_import_in_product_code_can_be_sent_to_code(
    tmp_path: Path,
) -> None:
    """Found in the expenses walkthrough: the diagnostician only saw `collection failure` for a
    test module whose import crashed in src/, called it unknown, and nothing reached code."""
    from aise.adapters import TestCase

    from .test_sandbox_flow import report

    failed = report("failed")
    broken = TestCase(
        nodeid="tests/integration/test_web.py::tests.integration.test_web",
        file="tests/integration/test_web.py",
        line=None,
        outcome="error",
        duration_s=0.0,
        message="collection failure",
        details=(
            "tests/integration/test_web.py:3: in <module>\n"
            "    from todo.web import create_app\n"
            "src/todo/web.py:30: in create_app\n"
            "    repository = TaskRepository()\n"
            "E   TypeError: TaskRepository.__init__() missing 1 required positional argument:"
            " 'db_path'"
        ),
    )
    failed = failed.model_copy(update={"tests": [broken, *failed.tests[1:]]})
    evidence = (
        "error: collection failure: tests/integration/test_web.py:3 -> src/todo/web.py:30; "
        "E TypeError: TaskRepository.__init__() missing 1 required positional argument: "
        "'db_path'"
    )
    diagnosis = DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="product_defect",
                explanation="Importing the web module raises in product code.",
                uncertainty="Only the constructor call is proven wrong.",
                evidence=[evidence],
                owner="code",
                summary="Pass the database path when the repository is created.",
                action="Create TaskRepository with its db_path in todo.web.",
            )
        ]
    )
    llm = ScriptedLLM([*scripts(), says(diagnosis)])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(failed)

    await TestAgent().draft(ctx)

    prompt = "\n".join(message.content or "" for message in llm.calls[-1].messages)
    assert "src/todo/web.py:30" in prompt and "TypeError" in prompt
    [stored] = load_run_sequence(ctx.workspace).runs[0].diagnoses
    assert stored.classification == "product_defect"
    assert stored.recommendation.code_request is not None


def test_a_collection_failure_gives_the_diagnosis_its_test_file_and_source() -> None:
    """Found in the expenses walkthrough: a module failed to import (its top-level import built
    the app on an unwritable default DB path). The collection nodeid `file::module` matched no
    scenario, so the diagnosis saw neither the test nor the source and guessed 'environment'."""
    from aise.phases.testing.diagnosis import FailureGroup, diagnosis_task

    from .conftest import approved_inputs, valid_plan

    plan = valid_plan(approved_inputs()[-1])
    group = FailureGroup(
        id="FG-1",
        kind="collection",
        nodeids=("tests/unit/test_service.py::tests.unit.test_service",),
        evidence=("collection failure",),
    )
    files = {"tests/unit/test_service.py": "from todo.app import app  # MARKER-TEST\n"}
    source = {"src/todo/service.py": "class TaskService:  # MARKER-SOURCE\n    pass\n"}

    task = diagnosis_task([group], plan, files, source)

    assert "MARKER-TEST" in task and "MARKER-SOURCE" in task


@pytest.mark.asyncio
async def test_one_bad_diagnosis_no_longer_discards_the_good_ones(tmp_path: Path) -> None:
    """Found in the tic-tac-toe walkthrough: five sound diagnoses (three product defects, two
    test defects) were all replaced by 'Review the failing tests manually' because one quote
    of the evidence was shortened. Quotes and trace refs that do not match are now dropped
    (never persisted); only a contradictory diagnosis falls back to unknown, alone."""
    from aise.phases.testing.diagnosis import failure_groups

    from .test_sandbox_flow import report

    failed = report("failed")
    cases = [
        failed.tests[0].model_copy(update={"message": "AssertionError: no draw message"}),
        failed.tests[1].model_copy(
            update={"outcome": "failed", "message": "AttributeError: no attribute 'cells'"}
        ),
        failed.tests[2],
    ]
    failed = failed.model_copy(update={"tests": cases})
    llm = ScriptedLLM([*scripts()])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(failed)

    def drafted(run_groups):  # type: ignore[no-untyped-def]
        draw, cells = sorted(run_groups, key=lambda group: group.nodeids[0])[::-1]
        return DiagnosisOutput(
            diagnoses=[
                DiagnosisDraft(
                    group_id=draw.id,
                    classification="product_defect",
                    explanation="The page loses the finished draw.",
                    uncertainty="Low.",
                    evidence=["no draw message (shortened quote)", draw.evidence[0]],
                    owner="code",
                    summary="Keep the finished game when the page is shown.",
                    action="Render the draw result instead of resetting the game.",
                    trace_refs=["REQ-1", "REQ-99"],
                ),
                DiagnosisDraft(  # contradictory: a product defect owned by the tests
                    group_id=cells.id,
                    classification="product_defect",
                    explanation="Unclear.",
                    uncertainty="High.",
                    evidence=[cells.evidence[0]],
                    owner="tests",
                    summary="Contradictory diagnosis.",
                    action="Nothing.",
                ),
            ]
        )

    agent = TestAgent()
    original = agent._model_diagnoses

    async def scripted(ctx, run, plan, files, inputs):  # type: ignore[no-untyped-def]
        llm._script.append(says(drafted(failure_groups(run))))
        return await original(ctx, run, plan, files, inputs)

    agent._model_diagnoses = scripted  # type: ignore[method-assign]
    await agent.draft(ctx)

    [run] = load_run_sequence(ctx.workspace).runs
    by_test = {item.nodeids[0]: item for item in run.diagnoses}
    draw = by_test["tests/unit/test_service.py::test_add_task"]
    cells = by_test["tests/integration/test_service.py::test_complete_task"]
    assert draw.classification == "product_defect"
    assert draw.recommendation.code_request is not None
    assert "shortened quote" not in run.model_dump_json()
    assert "REQ-99" not in run.model_dump_json()
    assert cells.classification == "unknown"
    assert "Contradictory diagnosis" not in run.model_dump_json()
