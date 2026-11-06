from pathlib import Path
from typing import Literal

import pytest

from aise.adapters import TestExecutionError
from aise.core import ScriptedLLM
from aise.phases.testing import ExecutionError, TestAgent, load_run_sequence
from aise.phases.testing.diagnosis import DiagnosisDraft, DiagnosisOutput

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
async def test_diagnostician_cannot_invent_evidence_or_persist_on_contract_failure(
    tmp_path: Path,
) -> None:
    from .test_sandbox_flow import report

    diagnosis = unknown_diagnosis(evidence="invented secret evidence")
    llm = ScriptedLLM([*scripts(), says(diagnosis)])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report("failed"))
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(ValueError, match="evidence"):
        await TestAgent().draft(ctx)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert not (ctx.workspace.root / "tests/aise-report.json").exists()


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
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(ValueError, match="owner"):
        await TestAgent().draft(ctx)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert not (ctx.workspace.root / "tests/aise-report.json").exists()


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
