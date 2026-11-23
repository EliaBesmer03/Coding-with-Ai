from pathlib import Path

import pytest

from aise.core import ScriptedLLM
from aise.phases.testing import TestAgent, load_run_sequence
from aise.phases.testing.diagnosis import DiagnosisDraft, DiagnosisOutput
from aise.phases.testing.render import PLAN_FILE, REPORT_FILE, render_run
from aise.store import FileChange
from aise.workflow import GateError

from .test_agent_draft import context, says
from .test_agent_revise import approved_fix_commit, failed_evidence
from .test_sandbox_flow import RecordingAdapter, report, scripts


async def passing_evidence(tmp_path: Path):
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = RecordingAdapter(report())
    agent = TestAgent()
    await agent.draft(ctx)
    return agent, ctx


def developer_update(ctx, path: str, content: str) -> str:
    commit = ctx.workspace.save(
        [FileChange(path=path, content=content)], ctx.developer, f"Developer changes {path}"
    )
    return commit.sha


@pytest.mark.asyncio
async def test_guard_accepts_current_passing_full_evidence_without_mutation(
    tmp_path: Path,
) -> None:
    agent, ctx = await passing_evidence(tmp_path)
    sequence = load_run_sequence(ctx.workspace)
    head = ctx.workspace.history(limit=1)[0].sha

    agent.validate_approval(ctx)

    assert sequence.final_full_run_id == sequence.runs[-1].id
    assert ctx.workspace.history(limit=1)[0].sha == head
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_guard_refuses_requirements_design_and_source_tampering_focally(
    tmp_path: Path,
) -> None:
    agent, ctx = await passing_evidence(tmp_path)
    changes = [
        ("requirements.md", ctx.workspace.read("requirements.md") + "\n"),
        ("design/class.mmd", ctx.workspace.read("design/class.mmd") + "\n"),
        ("src/todo/service.py", ctx.workspace.read("src/todo/service.py") + "\n"),
    ]
    for path, content in changes:
        sha = developer_update(ctx, path, content)
        before = ctx.workspace.history(limit=1)[0].sha
        with pytest.raises(GateError, match=r"stale|invalid|does not match|changed|structure"):
            agent.validate_approval(ctx)
        assert ctx.workspace.history(limit=1)[0].sha == before == sha
        assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_guard_refuses_test_plan_and_report_tampering_focally(tmp_path: Path) -> None:
    agent, ctx = await passing_evidence(tmp_path)
    sequence = load_run_sequence(ctx.workspace)
    plan_text = ctx.workspace.read(PLAN_FILE)
    report_text = render_run(sequence)

    ctx.workspace.save(
        [FileChange(path=PLAN_FILE, content=plan_text + "\n")],
        ctx.author,
        "Testing agent rewrites plan",
    )
    with pytest.raises(GateError, match=r"stale|invalid|does not match|plan"):
        agent.validate_approval(ctx)

    ctx.workspace.save(
        [FileChange(path=PLAN_FILE, content=plan_text)],
        ctx.author,
        "Testing agent restores plan",
    )
    ctx.workspace.save(
        [FileChange(path=REPORT_FILE, content=report_text + "\n")],
        ctx.developer,
        "Developer rewrites report",
    )
    with pytest.raises(GateError, match=r"developer|does not match|stale"):
        agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_guard_refuses_missing_evidence_and_restart_without_regression(
    tmp_path: Path,
) -> None:
    agent, ctx = await passing_evidence(tmp_path)
    ctx.workspace.save(
        [FileChange(path=REPORT_FILE, content=None)],
        ctx.developer,
        "Developer removes report",
    )
    with pytest.raises(GateError, match=r"missing|invalid"):
        agent.validate_approval(ctx)

    with pytest.raises(GateError, match=r"missing|invalid"):
        TestAgent().validate_approval(ctx)


@pytest.mark.asyncio
async def test_guard_refuses_failed_and_nonfinal_reruns_after_restart(tmp_path: Path) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    approved_fix_commit(ctx)
    adapter.results = [report("failed")]
    ctx.runner._llm._script.append(
        says(
            DiagnosisOutput(
                diagnoses=[
                    DiagnosisDraft(
                        group_id="GRP-1",
                        classification="unknown",
                        explanation="The failure remains unexplained after the fix.",
                        uncertainty="A product or test defect remains possible.",
                        evidence=["failed: failed"],
                        owner="unknown",
                        summary="Investigate the remaining failure.",
                        action="Review the persisted run evidence.",
                    )
                ]
            )
        )
    )
    await agent.revise(ctx, "Re-run failed tests")

    with pytest.raises(GateError, match=r"passing|final|full"):
        agent.validate_approval(ctx)
    with pytest.raises(GateError, match=r"passing|final|full"):
        TestAgent().validate_approval(ctx)
