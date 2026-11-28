"""Read-only P5 evidence for the web shell; templates contain no evidence logic."""

import hashlib
from dataclasses import dataclass, field
from typing import Any

from aise.adapters import TestReport
from aise.phases.codegen import CodePlanContractError, load_plan
from aise.phases.design import DesignModel, DesignModelError, load_model
from aise.phases.testing import (
    CompletedExecution,
    FailureDiagnosis,
    MutationPatch,
    MutationReport,
    RunEvidence,
    RunSequence,
    TestFinding,
    TestPlan,
    TestScenario,
    final_evidence_problem,
    load_mutation_report,
    load_run_sequence,
    load_test_plan,
    mutation_report_is_current,
)
from aise.phases.testing.render import PLAN_FILE
from aise.phases.testing.reporting import CoverageSummary, aggregate_coverage
from aise.phases.testing.staging import input_fingerprints
from aise.store import Workspace
from aise.store.requirements import RequirementsDoc


@dataclass(frozen=True)
class TestCaseView:
    nodeid: str
    outcome: str
    file: str
    line: int | None
    duration_s: float
    message: str | None


@dataclass(frozen=True)
class CoverageRow:
    path: str
    line_rate: float
    branch_rate: float | None
    statements_covered: int
    statements_total: int
    missing_lines: list[int]
    missing_branches: list[str]


@dataclass(frozen=True)
class RunView:
    run: RunEvidence
    report: TestReport | None
    coverage: CoverageSummary | None
    rows: list[CoverageRow] = field(default_factory=list)
    tests: list[TestCaseView] = field(default_factory=list)

    @property
    def status(self) -> str:
        execution = self.run.execution
        if isinstance(execution, CompletedExecution):
            return str(execution.report.status)
        return "execution error"

    @property
    def error(self) -> str | None:
        execution = self.run.execution
        if isinstance(execution, CompletedExecution):
            return None
        return str(execution.message)

    @property
    def passed(self) -> bool:
        return self.status == "passed" and self.error is None

    @property
    def counts(self) -> dict[str, int]:
        if self.report is None:
            return {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
        counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
        for item in self.report.tests:
            counts[item.outcome] += 1
        return counts

    @property
    def duration_s(self) -> float | None:
        return self.report.duration_s if self.report is not None else None

    @property
    def has_static_errors(self) -> bool:
        return any(item.severity == "error" for item in self.run.findings)


@dataclass(frozen=True)
class MutationView:
    id: str
    path: str
    line: int
    operator: str
    outcome: str
    killing_tests: list[str]
    explanation: str | None


@dataclass(frozen=True)
class ManagedFileView:
    path: str
    sha256: str
    origin: str
    current_sha256: str | None

    @property
    def matches(self) -> bool:
        return self.current_sha256 == self.sha256


@dataclass(frozen=True)
class DiagnosisGroupView:
    classification: str
    owner: str
    diagnoses: list[FailureDiagnosis]


@dataclass(frozen=True)
class CoverageTargetView:
    id: str
    title: str
    kind: str
    covered: bool


@dataclass(frozen=True)
class TestingView:
    state: str  # error | not_started | stale | failing | current
    problem: str | None = None
    plan: TestPlan | None = None
    sequence: RunSequence | None = None
    selected: RunView | None = None
    full: RunView | None = None
    scenarios: list[TestScenario] = field(default_factory=list)
    managed_files: list[ManagedFileView] = field(default_factory=list)
    findings: list[TestFinding] = field(default_factory=list)
    diagnoses: list[FailureDiagnosis] = field(default_factory=list)
    diagnosis_groups: list[DiagnosisGroupView] = field(default_factory=list)
    mutations: list[MutationView] = field(default_factory=list)
    proof_baseline: RunView | None = None
    proof_injected: RunView | None = None
    proof_restored: RunView | None = None
    proof_patch: MutationPatch | None = None
    mutations_stale: bool = False  # mutation evidence binds another plan, suite or source
    trace_targets: list[CoverageTargetView] = field(default_factory=list)
    proposal: Any | None = None
    can_run_all: bool = False
    can_rerun: bool = False
    can_analyze: bool = False
    can_send_to_code: bool = False

    @property
    def current(self) -> bool:
        return self.state == "current"

    @property
    def failed_nodeids(self) -> list[str]:
        if self.full is None or self.full.report is None:
            return []
        return [item.nodeid for item in self.full.report.failed()]

    @property
    def line_target_percent(self) -> int | None:
        return round(self.plan.line_coverage_target * 100) if self.plan is not None else None

    @property
    def branch_target_percent(self) -> int | None:
        return round(self.plan.branch_coverage_target * 100) if self.plan is not None else None

    @property
    def trace_covered(self) -> int:
        return sum(item.covered for item in self.trace_targets)

    @property
    def candidates(self) -> list[FailureDiagnosis]:
        return [
            item
            for item in self.diagnoses
            if item.recommendation.owner == "code" and item.recommendation.code_request is not None
        ]


def suite_correction(diagnoses: list[FailureDiagnosis]) -> str | None:
    """The test revision request for the diagnoses that blame the tests (None: there are none).

    Found in the habit-tracker walkthrough: the diagnosis named the wrong test helper and the
    correction, yet the developer was asked to type it; this sends it in one click."""
    defects = [item for item in diagnoses if item.recommendation.owner == "tests"]
    if not defects:
        return None
    lines = []
    for item in defects:
        shown = ", ".join(item.nodeids[:12]) + (" …" if len(item.nodeids) > 12 else "")
        lines.append(
            f"- {item.id} ({len(item.nodeids)} failing: {shown})\n"
            f"  Problem: {item.recommendation.summary}\n"
            f"  Correction: {item.recommendation.action}"
        )
    return (
        "Correct the tests as the failure diagnoses recommend; they found a defect in the tests, "
        "not in the product. Keep every expected value from the requirements, never weaken an "
        "oracle, and change nothing else:\n" + "\n".join(lines)
    )


def testing_view(
    workspace: Workspace,
    proposal: Any | None = None,
    *,
    busy: bool = False,
    can_revise: bool = True,
    phase_status: str | None = None,
) -> TestingView:
    """Load persisted evidence into a display model; malformed state stays readable."""
    if not (workspace.root / PLAN_FILE).is_file():
        return TestingView(state="not_started", proposal=proposal)
    try:
        plan = load_test_plan(workspace)
    except ValueError as exc:
        return TestingView(
            state="error",
            problem=f"Test plan is unreadable: {exc}",
            proposal=proposal,
        )
    try:
        sequence = load_run_sequence(workspace)
    except ValueError as exc:
        return TestingView(
            state="error",
            problem=f"Test evidence is unreadable: {exc}",
            plan=plan,
            proposal=proposal,
        )

    selected_run = next((item for item in reversed(sequence.runs) if item.kind == "selected"), None)
    full_run = next((item for item in reversed(sequence.runs) if item.kind == "full"), None)
    latest = sequence.runs[-1]
    selected = _run_view(selected_run) if selected_run is not None else None
    full = _run_view(full_run) if full_run is not None else None
    final = (
        sequence.final_full_run_id is not None
        and sequence.final_full_run_id == latest.id
        and latest.kind == "full"
        and full is not None
        and full.passed
        and not full.has_static_errors
    )
    trace_targets = _trace_targets(workspace, plan)
    stale = _is_stale(workspace, plan) or phase_status == "stale"
    # "current" means exactly what the approval guard accepts: same fingerprints, same git
    # authentication (shared with P5), so the badge can never promise refused evidence.
    evidence_problem = final_evidence_problem(workspace, plan, sequence) if final else None
    if stale or evidence_problem is not None:
        state = "stale"
    elif final:
        state = "current"
    elif full is not None and full.passed:
        state = "incomplete"
    else:
        state = "failing"
    mutation_report = _mutation_report(workspace)
    proof_baseline = proof_injected = proof_restored = None
    proof_patch = None
    mutations_stale = mutation_report is not None and not mutation_report_is_current(
        workspace, plan, mutation_report
    )
    if (
        mutation_report is not None
        and not mutations_stale
        and mutation_report.defect_proof is not None
    ):
        proof = mutation_report.defect_proof
        proof_baseline = _run_view(proof.baseline)
        proof_injected = _run_view(proof.injected_failure)
        proof_restored = _run_view(proof.restored)
        proof_patch = proof.mutation

    actions = not busy and can_revise
    diagnoses = list(latest.diagnoses)
    can_send = actions and any(
        item.recommendation.owner == "code" and item.recommendation.code_request is not None
        for item in diagnoses
    )
    return TestingView(
        state=state,
        problem=evidence_problem,
        plan=plan,
        sequence=sequence,
        selected=selected,
        full=full,
        scenarios=sorted(plan.scenarios, key=lambda item: item.id),
        managed_files=_managed_files(workspace, plan),
        findings=list(latest.findings),
        diagnoses=diagnoses,
        diagnosis_groups=_diagnosis_groups(diagnoses),
        mutations=_mutation_views(mutation_report) if mutation_report is not None else [],
        proof_baseline=proof_baseline,
        proof_injected=proof_injected,
        proof_restored=proof_restored,
        proof_patch=proof_patch,
        mutations_stale=mutations_stale,
        trace_targets=trace_targets,
        proposal=proposal,
        can_run_all=actions,
        can_rerun=actions and bool(_failed_nodeids(sequence)),
        can_analyze=actions
        and bool(full is not None and full.passed and final and evidence_problem is None),
        can_send_to_code=can_send,
    )


def _managed_files(workspace: Workspace, plan: TestPlan) -> list[ManagedFileView]:
    views = []
    for item in sorted(plan.managed_files, key=lambda value: value.path):
        try:
            current = hashlib.sha256(workspace.read(item.path).encode()).hexdigest()
        except (OSError, ValueError):
            current = None
        views.append(
            ManagedFileView(
                path=item.path,
                sha256=item.sha256,
                origin=item.origin,
                current_sha256=current,
            )
        )
    return views


def _diagnosis_groups(diagnoses: list[FailureDiagnosis]) -> list[DiagnosisGroupView]:
    grouped: dict[tuple[str, str], list[FailureDiagnosis]] = {}
    for diagnosis in diagnoses:
        key = (diagnosis.classification, diagnosis.recommendation.owner)
        grouped.setdefault(key, []).append(diagnosis)
    return [
        DiagnosisGroupView(classification=classification, owner=owner, diagnoses=items)
        for (classification, owner), items in sorted(grouped.items())
    ]


def _is_stale(workspace: Workspace, plan: TestPlan) -> bool:
    try:
        current = input_fingerprints(workspace, load_plan(workspace))
    except (ValueError, OSError, CodePlanContractError):
        return True
    return bool(current != plan.inputs)


def _failed_nodeids(sequence: RunSequence) -> list[str]:
    latest: dict[str, Any] = {}
    for run in sequence.runs:
        if not isinstance(run.execution, CompletedExecution):
            continue
        for item in run.execution.report.tests:
            latest[item.nodeid] = item
    return sorted(nodeid for nodeid, item in latest.items() if item.outcome in ("failed", "error"))


def _trace_targets(workspace: Workspace, plan: TestPlan) -> list[CoverageTargetView]:
    try:
        requirements = workspace.requirements()
        design = load_model(workspace)
    except (ValueError, DesignModelError, OSError):
        return []
    if design is None:
        return []
    covered_requirements = {
        reference for scenario in plan.scenarios for reference in scenario.requirements
    }
    covered_use_cases = {
        reference for scenario in plan.scenarios for reference in scenario.use_cases
    }
    return [
        *(
            CoverageTargetView(
                id=reference,
                title=_requirement_title(requirements, reference),
                kind="functional requirement",
                covered=reference in covered_requirements,
            )
            for reference in sorted(
                item.id for item in requirements.requirements if item.type == "functional"
            )
        ),
        *(
            CoverageTargetView(
                id=reference,
                title=_use_case_title(design, reference),
                kind="use case",
                covered=reference in covered_use_cases,
            )
            for reference in sorted(item.id for item in design.use_cases)
        ),
    ]


def _requirement_title(document: RequirementsDoc, reference: str) -> str:
    requirement = document.get(reference)
    return requirement.title if requirement is not None else reference


def _use_case_title(design: DesignModel, reference: str) -> str:
    use_case = next((item for item in design.use_cases if item.id == reference), None)
    return use_case.name if use_case is not None else reference


def _run_view(run: RunEvidence) -> RunView:
    if not isinstance(run.execution, CompletedExecution):
        return RunView(run=run, report=None, coverage=None)
    report = run.execution.report
    rows = [
        CoverageRow(
            path=path,
            line_rate=item.line_rate,
            branch_rate=item.branch_rate,
            statements_covered=item.statements_covered,
            statements_total=item.statements_total,
            missing_lines=item.missing_lines,
            missing_branches=item.missing_branches,
        )
        for path, item in sorted(report.coverage_details.items())
    ]
    tests = [
        TestCaseView(
            nodeid=item.nodeid,
            outcome=item.outcome,
            file=item.file,
            line=item.line,
            duration_s=item.duration_s,
            message=item.message,
        )
        for item in report.tests
        if item.outcome in ("failed", "error", "skipped")
    ]
    return RunView(
        run=run,
        report=report,
        coverage=aggregate_coverage(report),
        rows=rows,
        tests=tests,
    )


def _mutation_report(workspace: Workspace) -> MutationReport | None:
    try:
        return load_mutation_report(workspace)
    except ValueError:
        return None


def _mutation_views(report: MutationReport) -> list[MutationView]:
    return [
        MutationView(
            id=item.patch.id,
            path=item.patch.path,
            line=item.patch.line,
            operator=item.patch.operator,
            outcome=item.outcome,
            killing_tests=item.killing_tests,
            explanation=item.explanation,
        )
        for item in report.results
    ]
