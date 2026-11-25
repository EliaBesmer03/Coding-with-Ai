"""P5 through the web shell: inspect evidence, run typed actions and hand off a defect."""

import difflib
import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from aise.adapters import FileCoverage, TestCase, TestReport
from aise.core import ScriptedLLM
from aise.phases.codegen import ReplaceFile, render_pyproject, render_readme
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.phases.testing import (
    CompletedExecution,
    DefectProof,
    MutationPatch,
    MutationReport,
    MutationResult,
    RunEvidence,
    RunSequence,
    TestPlan,
    TestProposalPayload,
    TestRevision,
    canonical_sha256,
    fingerprint,
    input_fingerprints,
)
from aise.phases.testing.render import (
    MUTATION_FILE,
    PLAN_FILE,
    REPORT_FILE,
    render_mutations,
    render_plan,
    render_run,
)
from aise.store import Author, FileChange
from aise.web.projects import Project, ProjectRegistry
from aise.workflow import (
    GateError,
    Phase,
    PhaseContext,
    PhaseOutcome,
    Proposal,
    ProposalOption,
    Status,
    new_proposal,
)

from ..phases.codegen.conftest import REQUIREMENTS, clean_files, todo_model, todo_plan
from ..phases.testing.conftest import valid_plan
from ..phases.testing.test_agent_draft import generated_files
from .conftest import make_client, make_settings

HOSTILE = '<img src=x onerror="alert(1)">'
AGENT = Author(kind="agent", name="test-agent")
DEVELOPER = Author(kind="developer", name="Eli")


def registry(client: TestClient) -> ProjectRegistry:
    return client.app.state.projects  # type: ignore[attr-defined,no-any-return]


def wait(client: TestClient) -> None:
    client.portal.call(registry(client).get("todo").wait)  # type: ignore[union-attr]


def reviewed_project(client: TestClient, llm: ScriptedLLM | None = None) -> Project:
    """Seed approved P1-P4 inputs and leave code/tests ready for P5 actions."""
    if llm is not None:
        client.app.state.settings.llm = llm  # type: ignore[attr-defined]
    project = registry(client).create("Todo", "A todo app.")
    workflow = project.workflow
    workflow.runner._llm = llm or ScriptedLLM([])  # type: ignore[attr-defined]
    workspace = workflow.workspace
    workspace.save_requirements(REQUIREMENTS, AGENT, "approved requirements")
    design = todo_model()
    files = {
        **clean_files(),
        DESIGN_FILE: model_text(design),
        **render_design(design),
        "pyproject.toml": render_pyproject(todo_plan()),
        "README.md": render_readme(todo_plan(), []),
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in sorted(files.items())],
        AGENT,
        "approved design and code",
    )
    head = workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        state = workflow.state.phases[phase]
        state.status = Status.APPROVED
        state.approved_sha = head
        state.approved_by = DEVELOPER.name
    workflow.state.phases[Phase.TESTS].status = Status.IN_REVIEW
    workflow.state.last_seen_sha = head
    return project


def evidence_report(
    *,
    status: str = "passed",
    message: str | None = None,
    tests: list[TestCase] | None = None,
) -> TestReport:
    source_paths = sorted(path for path in clean_files() if path.startswith("src/"))
    coverage = {
        path: FileCoverage(
            line_rate=0.8,
            branch_rate=0.75,
            statements_covered=8,
            statements_total=10,
            branches_covered=3,
            branches_total=4,
            missing_lines=[9, 10],
            missing_branches=["6->8", "10->12"],
        )
        for path in source_paths
    }
    return TestReport(
        status=status,  # type: ignore[arg-type]
        tests=tests or [],
        coverage={path: item.line_rate for path, item in coverage.items()},
        duration_s=0.42,
        output_tail=f"report tail {HOSTILE}",
        coverage_details=coverage,
    )


def evidence_models(project: Project, *, failing: bool = False) -> tuple[TestPlan, RunSequence]:
    workspace = project.workflow.workspace
    tests = {item.path: item.content for item in generated_files()}
    for path, content in tests.items():
        (workspace.root / path).parent.mkdir(parents=True, exist_ok=True)
        (workspace.root / path).write_text(content)
    inputs = input_fingerprints(workspace, todo_plan())
    plan = valid_plan(
        inputs,
        {path: content.encode() for path, content in tests.items()},
    )
    test_cases = [
        TestCase(
            nodeid="tests/unit/test_service.py::test_add_task",
            file="tests/unit/test_service.py",
            line=4,
            outcome="failed" if failing else "passed",
            duration_s=0.01,
            message=f"assertion {HOSTILE}" if failing else None,
        ),
        TestCase(
            nodeid="tests/unit/test_service.py::test_complete_task",
            file="tests/unit/test_service.py",
            line=9,
            outcome="passed",
            duration_s=0.01,
        ),
        TestCase(
            nodeid="tests/unit/test_service.py::test_response_time",
            file="tests/unit/test_service.py",
            line=14,
            outcome="passed",
            duration_s=0.01,
        ),
    ]
    report_model = evidence_report(
        status="failed" if failing else "passed",
        tests=test_cases,
    )
    head = workspace.history(limit=1)[0].sha
    now = datetime.now(UTC)
    run = RunEvidence(
        id="RUN-1",
        kind="full",
        started_at=now,
        finished_at=now,
        plan_sha256=canonical_sha256(plan),
        source_sha256=plan.inputs.source_sha256,
        tests_sha256=fingerprint({path: data.encode() for path, data in tests.items()}),
        source_commit_sha=head,
        execution=CompletedExecution(report=report_model),
    )
    sequence = RunSequence(
        id="SEQ-1",
        trigger="initial",
        trigger_commit_sha=None,
        runs=[run],
        final_full_run_id=None if failing else run.id,
    )
    return plan, sequence


def save_evidence(project: Project, *, failing: bool = False) -> tuple[TestPlan, RunSequence]:
    plan, sequence = evidence_models(project, failing=failing)
    workspace = project.workflow.workspace
    workspace.save(
        [
            *(FileChange(path=item.path, content=item.content) for item in generated_files()),
            FileChange(path=PLAN_FILE, content=render_plan(plan)),
            FileChange(path=REPORT_FILE, content=render_run(sequence)),
        ],
        AGENT,
        "P5 evidence",
    )
    return plan, sequence


def defect_report(plan: TestPlan, sequence: RunSequence) -> MutationReport:
    original = "def complete(value: bool) -> bool:\n    return value\n"
    mutated = "def complete(value: bool) -> bool:\n    return None\n"
    # The proof must bind the current source: mutation evidence for other inputs is shown stale.
    source_sha = plan.inputs.source_sha256
    mutated_sha = "b" * 64
    unified = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            mutated.splitlines(keepends=True),
            fromfile="src/todo/service.py",
            tofile="src/todo/service.py",
        )
    )
    patch = MutationPatch(
        id=f"MUT-1 {HOSTILE}",
        path="src/todo/service.py",
        line=2,
        operator="replace-return",
        original_sha256=hashlib.sha256(original.encode()).hexdigest(),
        mutated_sha256=hashlib.sha256(mutated.encode()).hexdigest(),
        original_source_sha256=source_sha,
        mutated_source_sha256=mutated_sha,
        unified_diff=unified,
        original_content=original,
        mutated_content=mutated,
    )
    baseline = sequence.runs[0].model_copy(update={"source_sha256": source_sha})
    injected = sequence.runs[0].model_copy(
        update={
            "id": "RUN-2",
            "source_sha256": mutated_sha,
            "source_commit_sha": None,
            "execution": CompletedExecution(
                report=evidence_report(
                    status="failed",
                    tests=[
                        TestCase(
                            nodeid="tests/unit/test_service.py::test_complete_task",
                            file="tests/unit/test_service.py",
                            line=9,
                            outcome="failed",
                            duration_s=0.01,
                            message=HOSTILE,
                        )
                    ],
                )
            ),
        }
    )
    restored = sequence.runs[0].model_copy(update={"id": "RUN-3", "source_sha256": source_sha})
    proof = DefectProof(
        baseline=baseline,
        mutation=patch,
        injected_failure=injected,
        restored=restored,
    )
    result = MutationResult(
        patch=patch,
        outcome="killed",
        run=injected,
        killing_tests=["tests/unit/test_service.py::test_complete_task"],
    )
    return MutationReport(
        plan_sha256=canonical_sha256(plan),
        source_sha256=source_sha,
        tests_sha256=fingerprint({item.path: item.content.encode() for item in generated_files()}),
        results=[result],
        defect_proof=proof,
    )


def test_tests_tab_shows_complete_escaped_evidence_and_browser_actions(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        plan, sequence = save_evidence(project)
        project.workflow.workspace.save(
            [
                FileChange(
                    path=MUTATION_FILE, content=render_mutations(defect_report(plan, sequence))
                )
            ],
            AGENT,
            "mutation proof",
        )
        tab = client.get("/p/todo/tabs/tests")
        shell = client.get("/p/todo?phase=tests")

    assert tab.status_code == 200
    assert "Plan · todo" in tab.text
    assert "TST-1" in tab.text and "Add a task" in tab.text
    assert "tests/unit/test_service.py" in tab.text
    assert "hash matches" in tab.text
    assert "Latest full run" in tab.text and "RUN-1" in tab.text
    assert "Line coverage 80.0%" in tab.text and "branch coverage 75.0%" in tab.text
    assert "missing lines" not in tab.text.lower() or "9, 10" in tab.text
    assert "Requirement and use-case trace coverage" in tab.text
    assert "4/4" in tab.text
    assert "MUT-1" in tab.text and "Controlled defect proof" in tab.text
    assert "Send to code" not in tab.text  # no code-owner diagnosis was persisted
    assert 'hx-post="/p/todo/phases/tests/tests/run-all"' in tab.text
    assert 'hx-get="/p/todo/tabs/tests"' in shell.text
    assert HOSTILE not in tab.text
    assert "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;" in tab.text


def test_stale_and_malformed_evidence_are_visible_and_escaped(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        save_evidence(project)
        workspace = project.workflow.workspace
        workspace.save(
            [
                FileChange(
                    path="src/todo/service.py",
                    content=clean_files()["src/todo/service.py"] + "\n# edit\n",
                )
            ],
            AGENT,
            "source changed after tests",
        )
        stale = client.get("/p/todo/tabs/tests").text
        (workspace.root / REPORT_FILE).write_text(f"{{not json {HOSTILE}")
        broken = client.get("/p/todo/tabs/tests").text

    assert "state-stale" in stale
    assert "does not match the current approved inputs" in stale
    assert "Test evidence is unreadable" in broken
    assert HOSTILE not in broken
    assert "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;" in broken


def test_failed_run_exposes_diagnosis_and_send_to_code_form(tmp_path: Path) -> None:
    calls: list[str] = []

    class RecordingHandoff:
        async def send_to_code(self, diagnosis_id: str) -> PhaseOutcome:
            calls.append(diagnosis_id)
            return PhaseOutcome(summary="handed off")

    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        _, sequence = save_evidence(project, failing=True)
        diagnosis = sequence.runs[0].diagnoses
        # Persist a trusted-looking product diagnosis through the public model boundary.
        from aise.phases.testing import CodeFixRequest, FailureDiagnosis, FixRecommendation
        from aise.phases.testing.render import render_run

        request = CodeFixRequest(
            diagnosis_ids=["DIA-1"],
            source_sha256=sequence.runs[0].source_sha256,
            instruction=f"Repair completion {HOSTILE}",
            evidence=["failed: failed"],
            trace_refs=["REQ-2"],
        )
        diagnosis_model = FailureDiagnosis(
            id="DIA-1",
            nodeids=["tests/unit/test_service.py::test_add_task"],
            classification="product_defect",
            explanation=f"Completion fails {HOSTILE}",
            evidence=["failed: failed"],
            recommendation=FixRecommendation(
                owner="code",
                summary="Fix completion.",
                evidence=["failed: failed"],
                action="Repair the service transition.",
                code_request=request,
            ),
        )
        run = sequence.runs[0].model_copy(update={"diagnoses": [diagnosis_model]})
        updated = sequence.model_copy(update={"runs": [run]})
        project.workflow.workspace.save(
            [FileChange(path=REPORT_FILE, content=render_run(updated))], AGENT, "diagnosis"
        )
        project.workflow.state.phases[Phase.CODE].status = Status.APPROVED
        tab = client.get("/p/todo/tabs/tests").text
        missing = client.post("/p/todo/phases/tests/tests/send-to-code", data={"diagnosis_id": ""})
        project.workflow.send_to_code = RecordingHandoff().send_to_code  # type: ignore[method-assign]
        sent = client.post(
            "/p/todo/phases/tests/tests/send-to-code", data={"diagnosis_id": "DIA-1"}
        )
        wait(client)

    assert diagnosis == []
    assert "DIA-1" in tab and "owner code" in tab
    assert 'name="diagnosis_id" value="DIA-1"' in tab
    assert "Send to code" in tab
    assert HOSTILE not in tab
    assert missing.status_code == 400
    assert sent.status_code == 202 and "DIA-1" in sent.text
    assert calls == ["DIA-1"]


def test_p5_actions_call_typed_workflow_boundaries_and_enforce_gates(tmp_path: Path) -> None:
    class RecordingReviseAgent:
        phase = Phase.TESTS

        def __init__(self) -> None:
            self.instructions: list[str] = []

        async def draft(self, ctx):  # type: ignore[no-untyped-def]
            return PhaseOutcome(summary="draft")

        async def revise(self, ctx, instruction):  # type: ignore[no-untyped-def]
            self.instructions.append(instruction)
            return PhaseOutcome(summary=instruction)

        async def discuss(self, ctx, message):  # type: ignore[no-untyped-def]
            return ""

    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        agent = RecordingReviseAgent()
        project.workflow.agents[Phase.TESTS] = agent  # type: ignore[assignment]
        first = client.post("/p/todo/phases/tests/tests/run-all")
        wait(client)
        second = client.post("/p/todo/phases/tests/tests/rerun-failed")
        wait(client)
        third = client.post("/p/todo/phases/tests/tests/analyze-strength")
        wait(client)
        wrong = client.post("/p/todo/phases/code/tests/run-all")

    assert first.status_code == 202 and "complete unchanged test suite" in first.text
    assert second.status_code == 202 and "previously failed tests" in second.text
    assert third.status_code == 202 and "mutation probe" in third.text
    assert agent.instructions == ["Run all tests", "Re-run failed tests", "Analyze test strength"]
    assert wrong.status_code == 400


def store_pending_test_proposal(project: Project) -> None:
    plan, _ = save_evidence(project)
    revision = TestRevision(
        explanation=f"Strengthen assertion {HOSTILE}",
        oracle_impact="Same requirement.",
        trace_impact="No trace change.",
        affected_nodeids=["tests/unit/test_service.py::test_add_task"],
        edits=[
            ReplaceFile(
                path="tests/unit/test_service.py",
                content=generated_files()[0].content + "\n# stronger\n",
                expected_sha256=hashlib.sha256(generated_files()[0].content.encode()).hexdigest(),
            )
        ],
    )
    payload = TestProposalPayload(
        plan=plan,
        revision=revision,
        input_sha256="a" * 64,
        findings=[],
    )
    proposal = new_proposal(
        project.workflow.workspace,
        Phase.TESTS,
        f"Proposal {HOSTILE}",
        [
            ProposalOption(
                title=f"Test change {HOSTILE}",
                explanation=f"Why {HOSTILE}",
                impact_text=f"Impact {HOSTILE}",
                payload=payload.model_dump(mode="json"),
            )
        ],
    )
    project.workflow._store_proposal(Phase.TESTS, proposal, "ready")


def test_pending_proposal_blocks_actions_and_is_rendered(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        store_pending_test_proposal(project)
        tab = client.get("/p/todo/tabs/tests").text
        blocked = client.post("/p/todo/phases/tests/tests/run-all")

    assert "Proposal for tests" in tab and "Test change" in tab
    assert HOSTILE not in tab
    assert blocked.status_code == 409
    assert "pending proposal" in blocked.text


def test_proposal_decisions_swap_only_the_rail_contents(tmp_path: Path) -> None:
    """The panel refreshes itself with outerHTML; its buttons must not inherit that swap,
    or accepting replaces the whole #rail element and later rail actions lose their target."""
    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        store_pending_test_proposal(project)
        tab = client.get("/p/todo/tabs/tests").text

    decision = r"<button[^>]*hx-post=\"[^\"]*/proposal/(?:accept/\d+|discard)\"[^>]*>"
    buttons = re.findall(decision, tab)
    assert len(buttons) == 2
    for button in buttons:
        assert 'hx-target="#rail"' in button
        assert 'hx-swap="innerHTML"' in button


def test_failed_test_proposal_accept_is_a_readable_refusal(tmp_path: Path) -> None:
    class FailingAcceptAgent:
        phase = Phase.TESTS

        async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
            return PhaseOutcome(summary="draft")

        async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
            return PhaseOutcome(summary=instruction)

        async def discuss(self, ctx: PhaseContext, message: str) -> str:
            return ""

        async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome:
            raise GateError("full test revision run did not pass (failed)")

    with make_client(make_settings(tmp_path), raise_errors=False) as client:
        project = reviewed_project(client)
        store_pending_test_proposal(project)
        project.workflow.agents[Phase.TESTS] = FailingAcceptAgent()
        response = client.post("/p/todo/phases/tests/proposal/accept/0")
        pending = project.workflow.status().phases[Phase.TESTS].proposal_id

    assert response.status_code == 409
    assert "full test revision run did not pass" in response.text
    assert "Something went wrong" not in response.text
    assert pending is not None


def test_second_p5_action_while_busy_says_an_operation_is_running(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = reviewed_project(client)
        save_evidence(project, failing=True)
        workflow = project.workflow
        assert client.portal is not None
        client.portal.call(workflow._lock.acquire)
        workflow.state.phases[Phase.TESTS].status = Status.WORKING
        responses = [
            client.post(f"/p/todo/phases/tests/tests/{action}")
            for action in ("run-all", "rerun-failed", "analyze-strength")
        ]
        handoff = client.post(
            "/p/todo/phases/tests/tests/send-to-code", data={"diagnosis_id": "DIA-1"}
        )
        workflow._lock.release()

    for response in [*responses, handoff]:
        assert response.status_code == 409
        assert "another operation is still running" in response.text
