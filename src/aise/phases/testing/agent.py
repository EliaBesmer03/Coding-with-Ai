"""P5 test-agent planning and in-memory writer slice."""

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, ClassVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from aise.adapters import (
    CodeModel,
    Function,
    ModuleModel,
    TestCase,
    TestExecutionError,
    TestReport,
)
from aise.adapters.python.testing import ReportError, dependency_imports, validate_nodeids
from aise.core import AgentSpec, ModelRole
from aise.core.events import redact_secret_values
from aise.phases.codegen import CodePlan, FileEdit, ReplaceFile, load_plan
from aise.phases.codegen import check_plan as check_code_plan
from aise.phases.codegen.advisory import blocking
from aise.phases.codegen.checks import check_code
from aise.phases.design.agent import design_json
from aise.phases.design.model import DesignModel, DesignModelError, load_model
from aise.phases.testing.checks import check_test_files, module_elements, type_check_tests
from aise.phases.testing.diagnosis import (
    DiagnosisDraft,
    DiagnosisOutput,
    deterministic_diagnosis,
    diagnosis_task,
    failure_groups,
    sanitize_report,
    trusted_diagnosis,
    unavailable_diagnosis,
)
from aise.phases.testing.evidence import (
    accepted_code_fix_commit,
    authenticate_evidence,
    authenticate_report,
    current_test_files,
    final_evidence_problem,
    mutation_report_is_current,
    newest_commit,
)
from aise.phases.testing.models import (
    AcceptanceRef,
    CodeFixRequest,
    CodeTarget,
    CompletedExecution,
    DefectProof,
    ExecutionError,
    FailureDiagnosis,
    InputFingerprints,
    ManagedTestFile,
    MutationPatch,
    MutationReport,
    MutationResult,
    Oracle,
    RunEvidence,
    RunSequence,
    Sha256,
    ShortText,
    TestFinding,
    TestLevel,
    TestPlan,
    TestProposalPayload,
    TestRevision,
    TestScenario,
)
from aise.phases.testing.mutations import (
    apply_mutation,
    candidate_mutations,
    file_sha256,
    mutation_score,
)
from aise.phases.testing.planning import COVERAGE_RULES, build_inventory, check_test_plan
from aise.phases.testing.render import (
    DEFECT_PROOF_FILE,
    MUTATION_FILE,
    PLAN_FILE,
    REPORT_FILE,
    load_mutation_report,
    load_run_sequence,
    load_test_plan,
    render_acceptance,
    render_defect_proof,
    render_mutations,
    render_plan,
    render_run,
)
from aise.phases.testing.reporting import check_test_run
from aise.phases.testing.revision import (
    TestEditConflictError,
    apply_test_edits,
    predicted_nodeids,
    refreshed_plan,
    restore_weakened_tests,
    revision_input_sha256,
    weakened_oracles,
)
from aise.phases.testing.staging import (
    canonical_sha256,
    fingerprint,
    input_fingerprints,
    source_snapshot,
    staged_workspace,
)
from aise.store import ArtifactKind, FileChange, Workspace
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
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

ORACLE_CONTRACT = """\
Oracle source contract (enforced exactly):
- Artefact source object: {"kind": "artifact", "ref": "<approved reference>"} plus optional
  "acceptance": {"requirement_id": "<REQ-id>", "criterion": <1-based int>}.
- <approved reference> must appear verbatim in one of the inventory lists above:
  functional_requirements, acceptance (REQ-n#k), use_cases, design_refs, or an approved
  decision id. The same scenario must also map that reference in requirements, acceptance,
  use_cases or design_refs.
- Developer source object: {"kind": "developer", "entry_index": <int>,
  "entry_sha256": "<64 hex>", "excerpt": "<verbatim from the exact entry>"}.
- Never put code in oracle.sources. "CodeModel:src/pkg/module.py:function" is invalid as
  oracle source ref: oracle truth must come from requirements, design or developer entries.
  Bind implementation code only through code_targets: {"path": "src/...", "element": "..."}.
- oracle.expected states observable behaviour supported by the sources; never copy or assert
  the current implementation output as truth."""

PLANNER = AgentSpec(name="test-planner", prompt="testing/plan", role=ModelRole.REASONING)
WRITER = AgentSpec(name="test-writer", prompt="testing/write", role=ModelRole.CODING)
REVIEWER = AgentSpec(name="test-reviewer", prompt="testing/review", role=ModelRole.REASONING)
EDITOR = AgentSpec(name="test-editor", prompt="testing/edit", role=ModelRole.CODING)
DIAGNOSTICIAN = AgentSpec(
    name="test-diagnostician",
    prompt="testing/diagnose",
    role=ModelRole.REASONING,
)
DISCUSS = AgentSpec(name="test-discuss", prompt="testing/discuss", role=ModelRole.REASONING)
_MAX_SUITE_BYTES = 4 * 1024 * 1024

TestSource = Annotated[str, StringConstraints(min_length=1, max_length=256 * 1024)]


class TestScenarioDraft(BaseModel):
    """Planner-owned scenario fields; trusted code assigns stable TST identifiers."""

    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    title: ShortText
    level: TestLevel
    automated: bool
    requirements: list[ShortText] = Field(default_factory=list, max_length=64)
    acceptance: list[AcceptanceRef] = Field(default_factory=list, max_length=64)
    use_cases: list[ShortText] = Field(default_factory=list, max_length=64)
    design_refs: list[ShortText] = Field(default_factory=list, max_length=64)
    code_targets: list[CodeTarget] = Field(default_factory=list, max_length=64)
    arrange: list[ShortText] = Field(default_factory=list, max_length=32)
    action: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)
    ]
    oracle: Oracle
    target_file: ShortText = Field(
        description=(
            "Relative path of the pytest file under tests/ that will contain this test, for "
            "example tests/unit/test_models.py. Never a src/ product module: the product "
            "module under test belongs in code_targets."
        )
    )
    test_name: ShortText | None = None
    manual_reason: ShortText | None = None

    @model_validator(mode="after")
    def _scenario_contract(self) -> "TestScenarioDraft":
        """Apply the persisted `TestScenario` rules here so a violation is reported to the
        planner inside its structured-output repair turn instead of crashing afterwards."""
        TestScenario.model_validate({"id": "TST-0", **self.model_dump()})
        return self


class TestPlanningOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    scenarios: list[TestScenarioDraft] = Field(default_factory=list, max_length=300)
    questions: list[ShortText] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def _decision(self) -> "TestPlanningOutput":
        # A complete plan with side questions is still a plan (the draft uses the scenarios);
        # only an answer with neither is invalid.
        if not self.scenarios and not self.questions:
            raise ValueError("return either scenarios or focused questions")
        return self


class GeneratedTestFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: ShortText
    content: TestSource


class TestReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    findings: list[TestFinding] = Field(default_factory=list, max_length=300)


class TestEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    path: ShortText
    expected_sha256: Sha256
    content: TestSource


@dataclass(frozen=True)
class TestDraft:
    __test__: ClassVar[bool] = False

    base_sha: str
    plan: TestPlan | None
    files: dict[str, str]
    findings: tuple[TestFinding, ...] = ()
    questions: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return (
            self.plan is not None
            and not self.questions
            and not any(item.severity == "error" for item in self.findings)
        )


@dataclass(frozen=True)
class _ApprovedInputs:
    requirements: RequirementsDoc
    design: DesignModel
    code_plan: CodePlan
    source: dict[str, str]
    code: CodeModel
    fingerprints: InputFingerprints


def _known_product_failures(ctx: PhaseContext) -> frozenset[str]:
    """Tests of the latest run that failed on a diagnosed product defect (owner: code)."""
    try:
        latest = load_run_sequence(ctx.workspace).runs[-1]
    except (FileNotFoundError, ValueError):  # no or unreadable evidence: tolerate nothing
        return frozenset()
    failing = _failing_nodeids(latest)
    return frozenset(
        nodeid
        for diagnosis in latest.diagnoses
        if diagnosis.recommendation.owner == "code"
        for nodeid in diagnosis.nodeids
        if nodeid in failing
    )


def _failing_nodeids(run: RunEvidence) -> set[str]:
    execution = run.execution
    if not isinstance(execution, CompletedExecution):
        return set()
    return {item.nodeid for item in execution.report.tests if item.outcome in ("failed", "error")}


def _is_placeholder(diagnosis: FailureDiagnosis) -> bool:
    return (
        diagnosis.classification == "unknown"
        and diagnosis.recommendation.summary == "Review the failing tests manually."
    )


def _with_restored_tests(
    revision: TestRevision,
    before: dict[str, str],
    files: dict[str, str],
    restored: list[str],
) -> TestRevision | None:
    """The revision with each weakened test put back; an edit left without a change is dropped
    (None: nothing but the weakening was proposed)."""
    edits: list[FileEdit] = []
    for edit in revision.edits:
        if isinstance(edit, ReplaceFile) and edit.path in files:
            if files[edit.path] == before.get(edit.path):
                continue
            edit = edit.model_copy(update={"content": files[edit.path]})
        edits.append(edit)
    if not edits:
        return None
    note = "aise restored these tests because the revision weakened them: " + ", ".join(restored)
    return revision.model_copy(
        update={
            "edits": edits,
            "oracle_impact": f"{revision.oracle_impact.rstrip()}\n{note}"[:16_000],
        }
    )


class _RevisionRunFailed(GateError):
    """A revision's test run failed; `details` lists the failing tests and their messages."""

    def __init__(self, message: str, details: str) -> None:
        super().__init__(message)
        self.details = details


@dataclass(frozen=True)
class _PreparedRevision:
    revision: TestRevision
    plan: TestPlan
    files: dict[str, str]
    changed_paths: list[str]
    nodeids: list[str]
    findings: list[TestFinding]


def _precheck_feedback(prepared: _PreparedRevision, failures: str) -> str:
    edited = {path: prepared.files[path] for path in prepared.changed_paths}
    return (
        "Your previous revision of these files failed aise's check of the changed tests:\n"
        f"{failures}\n\nYour previous edited files:\n{json.dumps(edited, indent=2)}\n\n"
        "Return a corrected complete revision of the same request. Expected values must still "
        "come from the requirements and the approved product source; never weaken an oracle "
        "just to make a test pass. Use the current file hashes listed above."
    )


class TestAgent:
    phase = Phase.TESTS
    __test__: ClassVar[bool] = False

    def __init__(self) -> None:
        self.candidate: TestDraft | None = None

    def preview(
        self,
        workspace: Workspace,
        proposal: Proposal,
        option: int,
    ) -> list[tuple[str, str, str]]:
        if proposal.phase is not Phase.TESTS or not 0 <= option < len(proposal.options):
            return []
        try:
            payload = TestProposalPayload.model_validate(proposal.options[option].payload)
            plan = load_test_plan(workspace)
            if _only_source_differs(plan.inputs, payload.plan.inputs):
                # proposed after an accepted code fix: revise/accept rebind the plan the same way
                plan = plan.model_copy(update={"inputs": payload.plan.inputs})
            files = _current_test_files(workspace)
            if payload.input_sha256 != revision_input_sha256(plan, files):
                return []
            applied = apply_test_edits(files, payload.revision.edits)
            candidate = refreshed_plan(plan, applied.files, payload.revision.added_scenarios)
            if candidate != payload.plan:
                return []
            if predicted_nodeids(candidate, applied.changed_paths) != sorted(
                payload.revision.affected_nodeids
            ):
                return []
            if weakened_oracles(files, applied.files, payload.revision.affected_nodeids):
                return []
            return applied.previews
        except (ValidationError, OSError, ValueError):
            return []

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return await self._draft_flow(ctx, regenerate=False)

    async def _draft_flow(self, ctx: PhaseContext, *, regenerate: bool) -> PhaseOutcome:
        """Plan, write, review and run a suite; `regenerate` replaces a stale suite."""
        candidate = await self._generate(ctx, regenerate=regenerate)
        if candidate.plan is not None and candidate.files:
            candidate = await self._review_and_repair(ctx, candidate)
        self.candidate = candidate
        if candidate.questions:
            return PhaseOutcome(
                summary="Testing needs developer input:\n"
                + "\n".join(f"- {item}" for item in candidate.questions),
                questions=list(candidate.questions),
            )
        errors = [item for item in candidate.findings if item.severity == "error"]
        if errors:
            details = "\n".join(f"- {_finding_text(item)}" for item in errors)
            advice = (
                "It remained after the one permitted test-only repair; resolve it before the "
                "suite can run."
                if candidate.files
                else "Resolve this test-plan finding before generation."
            )
            return PhaseOutcome(
                summary="The proposed test plan is not yet trustworthy:\n" + details,
                questions=[f"{_finding_text(item)}. {advice}" for item in errors],
            )
        return await self._execute_and_persist(ctx, candidate, replace=regenerate)

    async def _execute_and_persist(
        self,
        ctx: PhaseContext,
        candidate: TestDraft,
        *,
        replace: bool = False,
    ) -> PhaseOutcome:
        if candidate.plan is None or not candidate.ready:
            raise GateError("only a fully validated candidate test suite may be executed")

        candidate_bytes = {
            path: content.encode("utf-8") for path, content in candidate.files.items()
        }
        started_at = datetime.now(UTC)
        try:
            with staged_workspace(ctx.workspace, candidate_bytes) as staged:
                report = sanitize_report(await ctx.adapter.run_tests(staged, branch_coverage=True))
            execution: CompletedExecution | ExecutionError = CompletedExecution(report=report)
        except TestExecutionError as exc:
            execution = ExecutionError(
                stage=exc.stage,
                error_type=type(exc).__name__,
                message=exc.safe_message or "Test execution failed.",
                recovery=_execution_recovery(exc.stage),
            )
        finished_at = datetime.now(UTC)

        if ctx.workspace.history(limit=1)[0].sha != candidate.base_sha:
            raise GateError("workspace changed while the candidate test suite was executed")
        current_inputs = _approved_inputs(ctx)
        if current_inputs.fingerprints != candidate.plan.inputs:
            raise GateError("approved inputs changed while the candidate test suite was executed")

        run = RunEvidence(
            id="RUN-1",
            kind="full",
            started_at=started_at,
            finished_at=finished_at,
            plan_sha256=canonical_sha256(candidate.plan),
            source_sha256=candidate.plan.inputs.source_sha256,
            tests_sha256=fingerprint(candidate_bytes),
            source_commit_sha=candidate.base_sha,
            execution=execution,
            findings=list(candidate.findings),
        )
        run_findings = check_test_run(
            candidate.plan,
            run,
            current_inputs.code,
            expected_plan_sha256=canonical_sha256(candidate.plan),
            expected_tests_sha256=fingerprint(candidate_bytes),
            expected_source_commit_sha=candidate.base_sha,
        )
        run = run.model_copy(update={"findings": [*candidate.findings, *run_findings]})
        passed = (
            isinstance(execution, CompletedExecution)
            and execution.report.status == "passed"
            and not any(item.severity == "error" for item in run.findings)
        )
        if not passed:
            run = await self._diagnose(
                ctx,
                run,
                candidate.plan,
                candidate.files,
                current_inputs,
            )
        sequence = RunSequence(
            id="SEQ-1",
            trigger="initial",
            trigger_commit_sha=None,
            runs=[run],
            final_full_run_id=run.id if passed else None,
        )
        changes = [
            *(FileChange(path=path, content=content) for path, content in candidate.files.items()),
            FileChange(path=PLAN_FILE, content=render_plan(candidate.plan)),
            FileChange(path=REPORT_FILE, content=render_run(sequence)),
        ]
        if replace:  # the previous suite and its evidence belong to superseded inputs
            keep = {*candidate.files, PLAN_FILE, REPORT_FILE}
            changes += [
                FileChange(path=path, content=None)
                for path in sorted(ctx.workspace.files(ArtifactKind.TEST))
                if path not in keep
            ]
        reason = "Regenerate and run test suite" if replace else "Generate and run test suite"
        commit = ctx.workspace.save(changes, ctx.author, reason)
        if passed:
            return PhaseOutcome(
                summary=(
                    f"Generated, checked and isolatedly ran {len(candidate.files)} test files. "
                    "The full test run passed and its evidence was committed atomically."
                ),
                commit=commit,
            )
        if isinstance(execution, ExecutionError):
            detail = f"{execution.stage}: {execution.message}"
            recovery = execution.recovery
        elif execution.report.status == "passed":
            detail = "the reported pass failed evidence validation"
            recovery = "Review the persisted report-integrity findings before retrying."
        else:
            detail = f"full test run status: {execution.report.status}"
            recovery = "Review the persisted run evidence before deciding the next correction."
        return PhaseOutcome(
            summary=(
                "The candidate suite and honest non-passing run evidence were committed "
                f"atomically ({detail})."
            ),
            commit=commit,
            questions=[recovery],
        )

    async def _diagnose(
        self,
        ctx: PhaseContext,
        run: RunEvidence,
        plan: TestPlan,
        files: dict[str, str],
        inputs: _ApprovedInputs,
    ) -> RunEvidence:
        """Attach diagnoses to a non-passing run; a diagnosis failure never loses the run."""
        try:
            diagnoses = await self._model_diagnoses(ctx, run, plan, files, inputs)
        except Exception as exc:  # model, budget, structured-output or trust-check failure
            groups = failure_groups(run)
            finding = TestFinding(
                rule="diagnosis-unavailable",
                severity="warning",
                message=(
                    f"Automated failure diagnosis failed ({type(exc).__name__}); the run evidence "
                    "is preserved unchanged and its failures need manual review."
                ),
            )
            return run.model_copy(
                update={
                    "findings": [*run.findings, finding],
                    "diagnoses": [
                        deterministic_diagnosis(f"DIA-{index}", group)
                        if group.kind != "test_failure"
                        else unavailable_diagnosis(f"DIA-{index}", group)
                        for index, group in enumerate(groups, start=1)
                    ],
                }
            )
        unavailable = [item.id for item in diagnoses if item.id and _is_placeholder(item)]
        if not unavailable:
            return run.model_copy(update={"diagnoses": diagnoses})
        finding = TestFinding(
            rule="diagnosis-unavailable",
            severity="warning",
            message=(
                f"The automated diagnosis of {', '.join(unavailable)} was rejected; those "
                "failures need manual review, the other diagnoses stand."
            ),
        )
        return run.model_copy(update={"diagnoses": diagnoses, "findings": [*run.findings, finding]})

    async def _model_diagnoses(
        self,
        ctx: PhaseContext,
        run: RunEvidence,
        plan: TestPlan,
        files: dict[str, str],
        inputs: _ApprovedInputs,
    ) -> list[FailureDiagnosis]:
        groups = failure_groups(run)
        deterministic = [group for group in groups if group.kind != "test_failure"]
        ambiguous = [group for group in groups if group.kind == "test_failure"]
        drafts: dict[str, DiagnosisDraft] = {}
        if ambiguous:
            response = await ctx.runner.run_structured(
                DIAGNOSTICIAN,
                diagnosis_task(ambiguous, plan, files, inputs.source),
                DiagnosisOutput,
                project_name=ctx.workspace.info.name,
            )
            # one diagnosis per group; a missing, duplicate or unknown group id only costs that
            # group its diagnosis (it falls back to the honest placeholder below)
            returned = [item.group_id for item in response.diagnoses]
            drafts = {
                item.group_id: item
                for item in response.diagnoses
                if returned.count(item.group_id) == 1
            }

        diagnoses: list[FailureDiagnosis] = []
        for index, group in enumerate(groups, start=1):
            diagnosis_id = f"DIA-{index}"
            if group in deterministic:
                diagnoses.append(deterministic_diagnosis(diagnosis_id, group))
            else:
                try:
                    diagnoses.append(
                        trusted_diagnosis(
                            diagnosis_id,
                            group,
                            drafts[group.id],
                            plan,
                            run.source_sha256,
                        )
                    )
                except (KeyError, ValueError):  # this group only (tic-tac-toe walkthrough)
                    diagnoses.append(unavailable_diagnosis(diagnosis_id, group))
        return diagnoses

    async def _review_and_repair(self, ctx: PhaseContext, draft: TestDraft) -> TestDraft:
        if draft.plan is None or not draft.files:
            return draft
        if ctx.workspace.history(limit=1)[0].sha != draft.base_sha:
            raise GateError("workspace changed while the candidate test suite was reviewed")

        inputs = _approved_inputs(ctx)
        scenarios_by_path: dict[str, list[TestScenario]] = defaultdict(list)
        for scenario in draft.plan.scenarios:
            scenarios_by_path[scenario.target_file].append(scenario)

        reviewed: list[TestFinding] = []
        # one review per file, independent of each other: run them concurrently
        reviews = await ctx.runner.gather(
            ctx.runner.run_structured(
                REVIEWER,
                _review_task(path, content, scenarios_by_path[path], draft.findings, inputs),
                TestReview,
                project_name=ctx.workspace.info.name,
            )
            for path, content in draft.files.items()
        )
        for (path, _content), review in zip(draft.files.items(), reviews, strict=True):
            scenarios = scenarios_by_path[path]
            scenario_ids = {item.id for item in scenarios}
            for finding in review.findings:
                # the review was of this file: a wrong path or an unknown scenario is a label
                # slip aise corrects instead of discarding the whole draft
                known = finding.scenario_id if finding.scenario_id in scenario_ids else None
                reviewed.append(finding.model_copy(update={"path": path, "scenario_id": known}))

        combined = [*draft.findings, *reviewed]
        errors_by_path: dict[str, list[TestFinding]] = defaultdict(list)
        for finding in combined:
            if finding.severity != "error":
                continue
            finding_path = _finding_path(finding, draft.plan, draft.files)
            if finding_path is not None:
                errors_by_path[finding_path].append(finding)

        files = dict(draft.files)
        repaired_paths: set[str] = set()
        to_repair = [path for path in files if errors_by_path.get(path)]
        edits = await ctx.runner.gather(  # each edit touches only its own file
            ctx.runner.run_structured(
                EDITOR,
                _edit_task(
                    path, files[path], scenarios_by_path[path], errors_by_path[path], inputs
                ),
                TestEdit,
                project_name=ctx.workspace.info.name,
            )
            for path in to_repair
        )
        for path, edit in zip(to_repair, edits, strict=True):
            # each edit was asked for one in-memory file: its path and hash are bound by aise
            current = files[path]
            if edit.content != current:
                files[path] = edit.content
                repaired_paths.add(path)

        total_bytes = sum(len(text.encode("utf-8")) for text in files.values())
        if total_bytes > _MAX_SUITE_BYTES:
            raise ValueError("reviewed test suite exceeds the 4 MiB safety limit")

        exact_files = {path: text.encode("utf-8") for path, text in files.items()}
        plan = _test_plan(inputs, draft.plan.scenarios, exact_files)
        findings = check_test_plan(
            plan,
            inputs.requirements,
            inputs.design,
            inputs.code_plan,
            inputs.code,
            inputs.fingerprints,
            ctx.conversation_entries,
            ctx.developer,
            exact_files,
        )
        findings += check_test_files(
            plan,
            files,
            ctx.workspace.trace_index(),
            inputs.code,
            allowed_imports=_dependency_imports(inputs.code_plan),
            sources=inputs.source,
        )
        findings += [
            item
            for item in reviewed
            if item.severity == "warning" or item.path not in repaired_paths
        ]
        if ctx.workspace.history(limit=1)[0].sha != draft.base_sha:
            raise GateError("workspace changed while the candidate test suite was reviewed")
        if _approved_inputs(ctx).fingerprints != inputs.fingerprints:
            raise GateError("approved inputs changed while the candidate test suite was reviewed")
        return TestDraft(
            base_sha=draft.base_sha,
            plan=plan,
            files=files,
            findings=tuple(findings),
        )

    async def _generate(self, ctx: PhaseContext, *, regenerate: bool = False) -> TestDraft:
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        existing = sorted(ctx.workspace.files(ArtifactKind.TEST))
        if existing and not regenerate:
            return TestDraft(
                base_sha=base_sha,
                plan=None,
                files={},
                questions=(
                    "Existing test content must be explicitly adopted and mapped before "
                    "P5 writes or runs it: " + ", ".join(existing),
                ),
            )

        traceable = ctx.workspace.trace_index().known_ids()
        task = _planning_task(inputs, ctx, traceable)
        decision = await ctx.runner.run_structured(
            PLANNER,
            task,
            TestPlanningOutput,
            project_name=ctx.workspace.info.name,
        )
        for attempt in range(2):
            if decision.questions and not decision.scenarios:
                return TestDraft(
                    base_sha=base_sha,
                    plan=None,
                    files={},
                    questions=tuple(decision.questions),
                )
            scenarios = _finalize_scenarios(decision.scenarios)
            target_paths = sorted({item.target_file for item in scenarios})
            placeholder_files = {path: b"" for path in target_paths}
            provisional = _test_plan(inputs, scenarios, placeholder_files)
            findings = check_test_plan(
                provisional,
                inputs.requirements,
                inputs.design,
                inputs.code_plan,
                inputs.code,
                inputs.fingerprints,
                ctx.conversation_entries,
                ctx.developer,
                placeholder_files,
            )
            findings += _untraceable_findings(scenarios, traceable)
            blocking = [item for item in findings if item.severity == "error"]
            gaps = [item for item in findings if item.rule in COVERAGE_RULES]
            if not blocking and (not gaps or attempt == 1):
                break  # coverage gaps get one correction, then they are shown, not fatal
            if attempt == 1:
                return TestDraft(
                    base_sha=base_sha,
                    plan=provisional,
                    files={},
                    findings=tuple(findings),
                )
            decision = await ctx.runner.run_structured(
                PLANNER,
                _plan_correction_task(task, decision, findings),
                TestPlanningOutput,
                project_name=ctx.workspace.info.name,
            )

        files: dict[str, str] = {}
        grouped = _writer_groups(scenarios)
        responses = await ctx.runner.gather(  # one writer per test file, independent
            ctx.runner.run_structured(
                WRITER,
                _writer_task(path, selected, inputs),
                GeneratedTestFile,
                project_name=ctx.workspace.info.name,
            )
            for path, selected in grouped
        )
        for (path, _selected), response in zip(grouped, responses, strict=True):
            files[path] = response.content  # the call was for `path`, whatever it is labelled

        manual_paths = sorted(
            {scenario.target_file for scenario in scenarios if not scenario.automated}
        )
        if manual_paths:
            provisional_bytes = {
                **{path: text.encode("utf-8") for path, text in files.items()},
                **{path: b"" for path in manual_paths},
            }
            acceptance = render_acceptance(_test_plan(inputs, scenarios, provisional_bytes))
            files.update({path: acceptance for path in manual_paths})

        total_bytes = sum(len(text.encode("utf-8")) for text in files.values())
        if total_bytes > _MAX_SUITE_BYTES:
            raise ValueError("generated test suite exceeds the 4 MiB safety limit")

        exact_files = {path: text.encode("utf-8") for path, text in files.items()}
        plan = _test_plan(inputs, scenarios, exact_files)
        findings = check_test_plan(
            plan,
            inputs.requirements,
            inputs.design,
            inputs.code_plan,
            inputs.code,
            inputs.fingerprints,
            ctx.conversation_entries,
            ctx.developer,
            exact_files,
        )
        findings += check_test_files(
            plan,
            files,
            ctx.workspace.trace_index(),
            inputs.code,
            allowed_imports=_dependency_imports(inputs.code_plan),
            sources=inputs.source,
        )
        return TestDraft(
            base_sha=base_sha,
            plan=plan,
            files=files,
            findings=tuple(findings),
        )

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        if _is_rerun_failed(instruction):
            return await self._rerun_failed_after_code_fix(ctx)
        if _is_run_all(instruction):
            return await self._run_all_tests(ctx)
        if _is_strength_request(instruction):
            return await self._analyze_strength(ctx)
        if not (ctx.workspace.root / PLAN_FILE).exists():
            # nothing was saved yet (the first draft stopped on its own checks): draft again
            return await self._draft_flow(ctx, regenerate=False)
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        if _plan_superseded(ctx, inputs):
            if _is_follow_change(instruction):
                # Tic-tac-toe walkthrough: one design change regenerated all 61 tests (15-25
                # min) and lost every earlier test fix. The existing suite is rebound to the
                # changed inputs and run once; it is planned again only when it no longer fits.
                try:
                    return await self._run_all_after_source_change(ctx, inputs)
                except GateError:
                    pass
            # requirements, design or the code plan changed: the suite is planned again from
            # the current approved inputs (same checks, review and isolated run as a draft)
            return await self._draft_flow(ctx, regenerate=True)
        plan = _plan_for_revision(ctx, inputs)
        files = _current_test_files(ctx.workspace)
        _checked_revision_suite(ctx, plan, files, inputs)
        task = _revision_task(instruction, plan, files, inputs)
        revision = await ctx.runner.run_structured(
            EDITOR, task, TestRevision, project_name=ctx.workspace.info.name
        )
        prepared = self._prepare_revision(ctx, revision, plan, files, inputs)
        if prepared is None:
            return PhaseOutcome(summary="No test change proposed: the request changes nothing.")
        passed, check, failures = await self._precheck_revision(
            ctx, prepared.plan, prepared.files, inputs, prepared.nodeids, base_sha
        )
        if not passed:
            # One correction with the exact failures (habit-tracker walkthrough: the developer
            # had to read the red test, discard the proposal and describe it again by hand).
            retry = await ctx.runner.run_structured(
                EDITOR,
                f"{task}\n\n{_precheck_feedback(prepared, failures)}",
                TestRevision,
                project_name=ctx.workspace.info.name,
            )
            corrected = self._prepare_revision(ctx, retry, plan, files, inputs)
            if corrected is not None:
                prepared = corrected
                passed, check, failures = await self._precheck_revision(
                    ctx, prepared.plan, prepared.files, inputs, prepared.nodeids, base_sha
                )
                check = f"{check.rstrip('.')} (after one automatic correction)."
        if not passed and failures:
            check = f"{check}\nStill failing:\n{failures[:1500]}"
        revision, applied_paths = prepared.revision, prepared.changed_paths
        current_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if current_sha != base_sha or pending:
            raise GateError(
                "workspace changed during test revision; refusing stale proposal "
                f"(base {base_sha}, current {current_sha}, pending {pending})"
            )
        payload = TestProposalPayload(
            plan=prepared.plan,
            revision=revision,
            input_sha256=revision_input_sha256(plan, files),
            findings=prepared.findings,
        )
        impact = (
            f"{check}\nOracle impact: {revision.oracle_impact}\n"
            f"Trace impact: {revision.trace_impact}"
        )
        option = ProposalOption(
            title=instruction.strip()[:80] or "Test revision",
            explanation=revision.explanation,
            impact_text=impact,
            payload=payload.model_dump(mode="json"),
        )
        summary = (
            f"Proposed {len(applied_paths)} hash-guarded test file change"
            f"{'s' if len(applied_paths) != 1 else ''} (accept or discard).\n{impact}"
        )
        return PhaseOutcome(
            summary=summary,
            proposal=new_proposal(ctx.workspace, Phase.TESTS, summary, [option]),
        )

    async def accept(
        self,
        ctx: PhaseContext,
        proposal: Proposal,
        option: int,
    ) -> PhaseOutcome:
        if proposal.phase is not Phase.TESTS or not 0 <= option < len(proposal.options):
            raise GateError("this is not a valid test proposal option")
        try:
            payload = TestProposalPayload.model_validate(proposal.options[option].payload)
        except ValidationError as exc:
            raise GateError(f"invalid proposal payload: {exc}") from exc

        inputs = _approved_inputs(ctx)
        plan = _plan_for_revision(ctx, inputs)
        files = _current_test_files(ctx.workspace)
        _checked_revision_suite(ctx, plan, files, inputs)
        if payload.input_sha256 != revision_input_sha256(plan, files):
            raise GateError("this test proposal is stale because its approved inputs changed")
        try:
            applied = apply_test_edits(files, payload.revision.edits)
        except TestEditConflictError as exc:
            raise GateError(f"this test proposal no longer applies: {exc}") from exc
        if not applied.changed_paths:
            raise GateError("this test proposal no longer applies: it changes no file")
        candidate_plan = _revised_plan(plan, applied.files, payload.revision)
        expected_nodeids = predicted_nodeids(candidate_plan, applied.changed_paths)
        if sorted(payload.revision.affected_nodeids) != expected_nodeids:
            raise GateError("this test proposal contains stale affected node IDs")
        weakened = weakened_oracles(files, applied.files, expected_nodeids)
        if weakened:
            raise GateError("test revision weakens an existing oracle: " + ", ".join(weakened))
        if candidate_plan != payload.plan:
            raise GateError("this test proposal contains a stale or tampered managed-file plan")
        findings = _checked_revision_suite(ctx, candidate_plan, applied.files, inputs)
        if findings != payload.findings:
            raise GateError("this test proposal contains stale or tampered findings")

        try:
            previous_sequence = load_run_sequence(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current test report is invalid: {exc}") from exc
        failing_before = _failing_nodeids(previous_sequence.runs[-1])
        tolerated = _known_product_failures(ctx)
        previous_text = ctx.workspace.read(REPORT_FILE)
        supersedes = hashlib.sha256(previous_text.encode()).hexdigest()
        base_sha = ctx.workspace.history(limit=1)[0].sha
        candidate_bytes = {path: content.encode() for path, content in applied.files.items()}
        plan_sha256 = canonical_sha256(candidate_plan)
        tests_sha256 = fingerprint(candidate_bytes)
        runs: list[RunEvidence] = []
        with staged_workspace(ctx.workspace, candidate_bytes) as staged:
            selected = await self._run_accepted_revision(
                ctx,
                staged,
                candidate_plan,
                inputs,
                run_id="RUN-1",
                previous_run_id=None,
                selected_nodeids=expected_nodeids,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                source_commit_sha=base_sha,
                tolerated=tolerated,
            )
            runs.append(selected)
            full = await self._run_rerun(
                ctx,
                staged,
                candidate_plan,
                inputs,
                run_id="RUN-2",
                previous_run_id=selected.id,
                selected_nodeids=None,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                source_commit_sha=base_sha,
                test_files=applied.files,
            )
            runs.append(full)
        # Tic-tac-toe walkthrough: a correct fix of ten broken tests was refused three times
        # because three product defects kept the full suite red. The changed tests must pass
        # (the selected run above) and nothing may fail that passed before; failures that were
        # already there stay recorded, diagnosed and never count as a final success.
        still_failing = _failing_nodeids(full)
        new_failures = still_failing - failing_before
        if isinstance(full.execution, CompletedExecution) and new_failures:
            failing_before |= await self._failing_without_revision(
                ctx, files, new_failures, applied.changed_paths
            )
        if not isinstance(full.execution, CompletedExecution) or not (
            still_failing <= failing_before
        ):
            report = _completed_report(full)
            failed = [
                f"- {item.nodeid}: {item.outcome}: {(item.message or '').strip()[:600]}"
                for item in (report.tests if report is not None else [])
                if item.outcome in ("failed", "error") and item.nodeid not in failing_before
            ][:20]
            status = report.status if report is not None else "execution error"
            raise _RevisionRunFailed(
                f"full test revision run did not pass ({status})",
                details="\n".join(failed) or "the complete suite could not be run",
            )

        latest_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if latest_sha != base_sha or pending:
            raise GateError(
                "workspace changed while accepting the test proposal; refusing stale save "
                f"(base {base_sha}, current {latest_sha}, pending {pending})"
            )
        sequence = RunSequence(
            id="SEQ-1",
            trigger="test_revision",
            trigger_commit_sha=None,
            supersedes_report_sha256=supersedes,
            runs=runs,
            final_full_run_id=full.id if _run_passed(full) else None,
        )
        changes = [
            FileChange(path=path, content=applied.files.get(path)) for path in applied.changed_paths
        ]
        changes += [
            FileChange(path=PLAN_FILE, content=render_plan(candidate_plan)),
            FileChange(path=REPORT_FILE, content=render_run(sequence)),
        ]
        chosen = proposal.options[option]
        commit = ctx.workspace.save(
            changes,
            ctx.author,
            f"Revise tests: {chosen.title[:60]}",
        )
        accepted = (
            f"Accepted {len(applied.changed_paths)} test file change"
            f"{'s' if len(applied.changed_paths) != 1 else ''}"
        )
        if still_failing:
            return PhaseOutcome(
                summary=(
                    f"{accepted}: the changed tests pass and nothing new fails; "
                    f"{len(still_failing)} test{'s' if len(still_failing) != 1 else ''} still "
                    "fail as before (see their diagnoses)."
                ),
                commit=commit,
            )
        return PhaseOutcome(
            summary=f"{accepted} after passing selected and full isolated runs.",
            commit=commit,
        )

    async def _failing_without_revision(
        self,
        ctx: PhaseContext,
        files: dict[str, str],
        nodeids: set[str],
        changed_paths: list[str],
    ) -> set[str]:
        """The given tests of untouched files that also fail on the current tests, without the
        revision. Group-chat e2e run (P7): a code change had broken eight untouched tests that
        had not run since, and Accept of an unrelated test fix was refused as if it broke them.
        """
        untouched = sorted(n for n in nodeids if n.split("::", 1)[0] not in changed_paths)
        if not untouched:
            return set()
        current = {path: content.encode() for path, content in files.items()}
        try:
            with staged_workspace(ctx.workspace, current) as staged:
                report = sanitize_report(await ctx.adapter.run_tests(staged, select=untouched))
        except TestExecutionError:
            return set()
        return {
            item.nodeid
            for item in report.tests
            if item.outcome in ("failed", "error") and item.nodeid in untouched
        }

    async def _run_accepted_revision(
        self,
        ctx: PhaseContext,
        staged: Path,
        plan: TestPlan,
        inputs: _ApprovedInputs,
        *,
        run_id: str,
        previous_run_id: str | None,
        selected_nodeids: list[str] | None,
        plan_sha256: str,
        tests_sha256: str,
        source_commit_sha: str,
        tolerated: frozenset[str] = frozenset(),
    ) -> RunEvidence:
        started_at = datetime.now(UTC)
        try:
            report = sanitize_report(
                await ctx.adapter.run_tests(
                    staged,
                    select=selected_nodeids,
                    branch_coverage=True,
                )
            )
        except TestExecutionError as exc:
            raise GateError(
                f"test revision execution failed at {exc.stage}: {exc.safe_message}"
            ) from exc
        finished_at = datetime.now(UTC)
        run = RunEvidence(
            id=run_id,
            kind="selected" if selected_nodeids is not None else "full",
            previous_run_id=previous_run_id,
            selected_nodeids=selected_nodeids or [],
            started_at=started_at,
            finished_at=finished_at,
            plan_sha256=plan_sha256,
            source_sha256=plan.inputs.source_sha256,
            tests_sha256=tests_sha256,
            source_commit_sha=source_commit_sha,
            execution=CompletedExecution(report=report),
        )
        findings = check_test_run(
            plan,
            run,
            inputs.code,
            expected_plan_sha256=plan_sha256,
            expected_tests_sha256=tests_sha256,
            expected_source_commit_sha=source_commit_sha,
        )
        run = run.model_copy(update={"findings": findings})
        errors = [item for item in findings if item.severity == "error"]
        # failures of a diagnosed product defect that failed before may stay red (tic-tac-toe
        # walkthrough: they are fixed through Send to code, not by the tests)
        new_failures = _failing_nodeids(run) - tolerated
        if (report.status != "passed" and (new_failures or report.status != "failed")) or errors:
            detail = "; ".join(_finding_text(item) for item in errors)
            suffix = f": {detail}" if detail else ""
            failed = [
                f"- {item.nodeid}: {item.outcome}: {(item.message or '').strip()[:600]}"
                for item in report.tests
                if item.outcome in ("failed", "error") and item.nodeid not in tolerated
            ][:20]
            raise _RevisionRunFailed(
                f"{run.kind} test revision run did not pass ({report.status}){suffix}",
                details="\n".join(failed) or redact_secret_values(report.output_tail[-2000:]),
            )
        return run

    def _prepare_revision(
        self,
        ctx: PhaseContext,
        revision: TestRevision,
        plan: TestPlan,
        files: dict[str, str],
        inputs: _ApprovedInputs,
    ) -> "_PreparedRevision | None":
        """Apply a revision in memory and run the deterministic gates (None: no change)."""
        try:
            applied = apply_test_edits(files, revision.edits)
        except TestEditConflictError as exc:
            raise GateError(f"test revision no longer applies: {exc}") from exc
        if not applied.changed_paths:
            return None
        candidate_plan = _revised_plan(plan, applied.files, revision)
        expected_nodeids = predicted_nodeids(candidate_plan, applied.changed_paths)
        # aise computes the affected tests itself (every test in an edited file); the model's
        # own list was compared and three revisions failed on it in the habit-tracker
        # walkthrough. The computed list is what preview and accept check against.
        revision = revision.model_copy(update={"affected_nodeids": expected_nodeids})
        restored_files, restored = restore_weakened_tests(files, applied.files, expected_nodeids)
        if restored:
            kept = _with_restored_tests(revision, files, restored_files, restored)
            if kept is None:  # the revision did nothing but weaken tests
                raise GateError("test revision weakens an existing oracle: " + ", ".join(restored))
            revision = kept
            try:
                applied = apply_test_edits(files, revision.edits)
            except TestEditConflictError as exc:
                raise GateError(f"test revision no longer applies: {exc}") from exc
            candidate_plan = _revised_plan(plan, applied.files, revision)
            expected_nodeids = predicted_nodeids(candidate_plan, applied.changed_paths)
            revision = revision.model_copy(update={"affected_nodeids": expected_nodeids})
        weakened = weakened_oracles(files, applied.files, expected_nodeids)
        if weakened:
            raise GateError("test revision weakens an existing oracle: " + ", ".join(weakened))
        findings = _checked_revision_suite(ctx, candidate_plan, applied.files, inputs)
        return _PreparedRevision(
            revision=revision,
            plan=candidate_plan,
            files=dict(applied.files),
            changed_paths=list(applied.changed_paths),
            nodeids=expected_nodeids,
            findings=findings,
        )

    async def _precheck_revision(
        self,
        ctx: PhaseContext,
        plan: TestPlan,
        files: dict[str, str],
        inputs: _ApprovedInputs,
        nodeids: list[str],
        base_sha: str,
    ) -> tuple[bool, str, str]:
        """Run the changed tests once before the proposal is shown (found in the expenses
        walkthrough: a red proposal was only discovered at Accept, and discarding it lost the
        good half). Nothing is recorded; Accept still runs the selected and the full suite.
        Returns (passed, the line shown on the proposal, the failures for a correction).

        The edited files are type-checked against the product source first (habit-tracker
        walkthrough: a helper called `HabitRepository()` without its required path); a crash
        found there needs no run and goes to the same one correction."""
        edited = {nodeid.split("::", 1)[0] for nodeid in nodeids}
        typed = type_check_tests(files, inputs.source, inputs.code, paths=edited)
        if typed:
            details = "\n".join(f"- {item.path}: {item.message}" for item in typed)
            line = (
                "Pre-check: the changed tests would crash (type check), so Accept will refuse "
                "this proposal."
            )
            return (
                False,
                line,
                f"Type check of the changed tests against the product source:\n{details}",
            )
        candidate = {path: content.encode() for path, content in files.items()}
        tolerated = _known_product_failures(ctx)
        try:
            with staged_workspace(ctx.workspace, candidate) as staged:
                checked = await self._run_accepted_revision(
                    ctx,
                    staged,
                    plan,
                    inputs,
                    run_id="RUN-1",
                    previous_run_id=None,
                    selected_nodeids=nodeids,
                    plan_sha256=canonical_sha256(plan),
                    tests_sha256=fingerprint(candidate),
                    source_commit_sha=base_sha,
                    tolerated=tolerated,
                )
        except _RevisionRunFailed as exc:
            line = (
                "Pre-check: the changed tests do NOT pass yet, so Accept will refuse this "
                f"proposal. Discard it and describe the correction again. ({exc})"
            )
            return False, line, exc.details
        except GateError as exc:
            line = (
                "Pre-check: the changed tests do NOT pass yet, so Accept will refuse this "
                f"proposal. Discard it and describe the correction again. ({exc})"
            )
            return False, line, str(exc)
        known = len(_failing_nodeids(checked))
        if known:
            return (
                True,
                f"Pre-check: the {len(nodeids)} changed test(s) pass, except {known} that fail "
                "on a diagnosed product defect (fix it with Send to code).",
                "",
            )
        return True, f"Pre-check: the {len(nodeids)} changed test(s) pass.", ""

    def validate_approval(self, ctx: PhaseContext) -> None:
        """Refuse approval unless the last linked run is current passing full evidence."""
        inputs = _approved_inputs(ctx)
        plan = _load_current_plan(ctx, inputs)
        sequence = _load_current_sequence(ctx.workspace)
        final_id = sequence.final_full_run_id
        if final_id is None:
            raise GateError("test approval requires a completed passing full test run")
        final = sequence.runs[-1]
        if final.id != final_id or final.kind != "full":
            raise GateError("the final full test run is not the last linked record")
        if not _run_passed(final):
            raise GateError("the final full test run is not passing or has invalid evidence")
        report = _completed_report(final)
        assert report is not None
        if report.status != "passed":
            raise GateError("the final full test run is not passing")
        if final.source_commit_sha is None:
            raise GateError("the final full test run has no source commit")
        current_tests = {
            path: content.encode() for path, content in _current_test_files(ctx.workspace).items()
        }
        findings = check_test_run(
            plan,
            final,
            inputs.code,
            expected_plan_sha256=canonical_sha256(plan),
            expected_tests_sha256=fingerprint(current_tests),
            expected_source_commit_sha=final.source_commit_sha,
        )
        errors = [item for item in findings if item.severity == "error"]
        if errors:
            details = "; ".join(_finding_text(item) for item in errors)
            raise GateError(f"test evidence is stale or invalid: {details}")
        problem = final_evidence_problem(ctx.workspace, plan, sequence)
        if problem is not None:
            raise GateError(problem)

    def code_fix_instruction(self, ctx: PhaseContext, diagnosis_id: str) -> str:
        """Render one persisted product-defect diagnosis into a deterministic P4 instruction."""
        sequence = _load_current_sequence(ctx.workspace)
        run, diagnosis = _find_code_diagnosis(ctx, sequence, diagnosis_id)
        request = diagnosis.recommendation.code_request
        if request is None:
            raise GateError(f"diagnosis {diagnosis_id} has no product-fix request")
        if request.source_sha256 != run.source_sha256:
            raise GateError("the product-fix request does not match the recorded source")
        if request.source_sha256 != _approved_inputs(ctx).fingerprints.source_sha256:
            raise GateError("the product-fix request is stale because the source changed")
        authenticate_report(ctx.workspace, sequence)
        return _render_code_fix(diagnosis, request, run)

    async def _rerun_failed_after_code_fix(self, ctx: PhaseContext) -> PhaseOutcome:
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        if _plan_superseded(ctx, inputs):
            # the design or requirements changed too: run the whole existing suite against
            # them instead of refusing (tic-tac-toe walkthrough)
            return await self._run_all_after_source_change(ctx, inputs)
        try:
            previous = load_test_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current test plan is invalid: {exc}") from exc
        if previous.inputs.requirements_sha256 != inputs.fingerprints.requirements_sha256:
            raise GateError("requirements changed after the recorded test run")
        if previous.inputs.design_sha256 != inputs.fingerprints.design_sha256:
            raise GateError("the design changed after the recorded test run")
        if previous.inputs.code_plan_sha256 != inputs.fingerprints.code_plan_sha256:
            raise GateError("the code plan changed after the recorded test run")
        if previous.inputs.source_sha256 == inputs.fingerprints.source_sha256:
            raise GateError("no approved code change has been recorded since the failed run")
        files = _current_test_files(ctx.workspace)
        plan = previous.model_copy(update={"inputs": inputs.fingerprints})
        _checked_revision_suite(ctx, plan, files, inputs)
        sequence = _load_current_sequence(ctx.workspace)
        # The prior report is historical evidence: authenticate its commit, its plan and its
        # tests from git history, then require the plan/test bytes it ran to be unchanged.
        report_commit = authenticate_evidence(ctx.workspace, previous, sequence)
        previous_run = sequence.runs[-1]
        candidate_bytes = {path: content.encode() for path, content in files.items()}
        if previous_run.plan_sha256 != canonical_sha256(previous):
            raise GateError("the test plan changed after the recorded failed run")
        if previous_run.tests_sha256 != fingerprint(candidate_bytes):
            raise GateError("the test files changed after the recorded failed run")
        if previous_run.source_sha256 != previous.inputs.source_sha256:
            raise GateError("the recorded failed run does not match its plan's source")
        if previous_run.source_commit_sha is None or not ctx.workspace.is_ancestor(
            previous_run.source_commit_sha, report_commit.sha
        ):
            raise GateError("the recorded failed run is not bound to its source commit")
        historical = _completed_report(previous_run)
        if historical is None or not historical.failed():
            raise GateError("the recorded test evidence has no failed tests to re-run")
        failed = _selectable_failed_nodeids(plan, historical.failed())
        if not failed:
            # e.g. a module that failed to import: no single planned test to select, so the
            # whole suite runs against the fixed code (end-to-end run)
            return await self._run_all_after_source_change(ctx, inputs)
        trigger = accepted_code_fix_commit(ctx.workspace, report_commit).sha
        previous_text = ctx.workspace.read(REPORT_FILE)
        supersedes = hashlib.sha256(previous_text.encode()).hexdigest()
        plan_sha256 = canonical_sha256(plan)
        tests_sha256 = fingerprint(candidate_bytes)
        runs: list[RunEvidence] = []
        with staged_workspace(ctx.workspace, candidate_bytes) as staged:
            selected = await self._run_rerun(
                ctx,
                staged,
                plan,
                inputs,
                run_id="RUN-1",
                previous_run_id=None,
                selected_nodeids=failed,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                source_commit_sha=trigger,
            )
            runs.append(selected)
            if _run_passed(selected):
                full = await self._run_rerun(
                    ctx,
                    staged,
                    plan,
                    inputs,
                    run_id="RUN-2",
                    previous_run_id=selected.id,
                    selected_nodeids=None,
                    plan_sha256=plan_sha256,
                    tests_sha256=tests_sha256,
                    source_commit_sha=trigger,
                )
                runs.append(full)
        latest_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if latest_sha != base_sha or pending:
            raise GateError(
                "workspace changed while re-running failed tests; refusing stale evidence "
                f"(base {base_sha}, current {latest_sha}, pending {pending})"
            )
        final = runs[-1] if runs[-1].kind == "full" and _run_passed(runs[-1]) else None
        saved = RunSequence(
            id="SEQ-1",
            trigger="code_fix",
            trigger_commit_sha=trigger,
            supersedes_report_sha256=supersedes,
            runs=runs,
            final_full_run_id=final.id if final is not None else None,
        )
        changes = [
            FileChange(path=PLAN_FILE, content=render_plan(plan)),
            FileChange(path=REPORT_FILE, content=render_run(saved)),
        ]
        commit = ctx.workspace.save(
            changes, ctx.author, "Re-run failed tests after approved code fix"
        )
        if final is not None:
            return PhaseOutcome(
                summary=(
                    "Re-ran the selected previously failing tests, then the complete suite. "
                    "Both passed under the approved code fix and their linked evidence was "
                    "committed."
                ),
                commit=commit,
            )
        if runs[-1].kind == "selected":
            detail = "the selected failed-test re-run did not pass; the full suite was not claimed"
            recovery = "Review the new selected-run evidence and correct the remaining failure."
        else:
            detail = "the selected tests passed, but the complete suite did not"
            recovery = "Review the linked full-run evidence before deciding the next correction."
        return PhaseOutcome(
            summary=f"Committed honest re-run evidence: {detail}.",
            commit=commit,
            questions=[recovery],
        )

    async def _analyze_strength(self, ctx: PhaseContext) -> PhaseOutcome:
        """Run one bounded mutation probe without ever changing tracked product source."""
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        plan = _load_current_plan(ctx, inputs)
        tests = _current_test_files(ctx.workspace)
        _checked_revision_suite(ctx, plan, tests, inputs)
        previous = _load_current_sequence(ctx.workspace)
        if previous.final_full_run_id is None or not _run_passed(previous.runs[-1]):
            raise GateError("a passing final full test run is required before mutation analysis")
        problem = final_evidence_problem(ctx.workspace, plan, previous)
        if problem is not None:
            raise GateError(f"mutation analysis requires current test evidence: {problem}")
        test_bytes = {path: content.encode() for path, content in tests.items()}
        plan_sha256 = canonical_sha256(plan)
        tests_sha256 = fingerprint(test_bytes)
        source_before = _source_snapshot(ctx.workspace, inputs.source)
        original_source_sha256 = fingerprint(source_before)
        if original_source_sha256 != inputs.fingerprints.source_sha256:
            raise GateError("approved source snapshot no longer matches the test plan")
        mutations = candidate_mutations(plan, inputs.source, tests)
        if not mutations:
            raise GateError("no bounded, traced source mutation could be constructed")
        baseline = await self._run_mutation_case(
            ctx,
            plan,
            inputs,
            tests,
            source_commit_sha=base_sha,
            run_id="RUN-1",
            previous_run_id=None,
            nodeids=None,
            expected_source_sha256=original_source_sha256,
            plan_sha256=plan_sha256,
            tests_sha256=tests_sha256,
            require_pass=True,
        )
        results: list[MutationResult] = []
        evidence: DefectProof | None = None
        for index, mutation in enumerate(mutations, start=1):
            mutated_source = _source_snapshot(
                ctx.workspace,
                apply_mutation(inputs.source, mutation),
            )
            mutated_sha256 = fingerprint(mutated_source)
            run = await self._run_mutation_case(
                ctx,
                plan,
                inputs,
                tests,
                source_commit_sha=None,
                run_id=f"RUN-{index + 1}",
                previous_run_id=baseline.id if index == 1 else None,
                nodeids=list(mutation.nodeids),
                expected_source_sha256=mutated_sha256,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                require_pass=False,
                staged_source=mutated_source,
            )
            report = _completed_report(run)
            if report is None:
                outcome = "error"
                killing: list[str] = []
                explanation = "temporary mutation execution did not complete"
            elif report.status == "failed" and report.failed():
                outcome = "killed"
                killing = [case.nodeid for case in report.failed()]
                explanation = None
            elif report.status == "passed":
                outcome = "survived"
                killing = []
                explanation = "the mapped tests passed with the mutated behavior"
            elif report.status == "timeout":
                outcome = "timeout"
                killing = []
                explanation = "the mutated behavior exceeded the execution limit"
            else:
                outcome = "invalid"
                killing = []
                explanation = "the mutated source could not be collected or executed"
            patch = MutationPatch(
                id=mutation.id,
                path=mutation.path,
                line=mutation.line,
                operator=mutation.operator,
                original_sha256=file_sha256(mutation.original),
                mutated_sha256=file_sha256(mutation.mutated),
                original_source_sha256=original_source_sha256,
                mutated_source_sha256=mutated_sha256,
                unified_diff=mutation.unified_diff,
                original_content=mutation.original,
                mutated_content=mutation.mutated,
            )
            results.append(
                MutationResult(
                    patch=patch,
                    outcome=outcome,
                    run=run,
                    killing_tests=killing,
                    explanation=explanation,
                )
            )
            if outcome == "killed" and evidence is None:
                restored = await self._run_mutation_case(
                    ctx,
                    plan,
                    inputs,
                    tests,
                    source_commit_sha=base_sha,
                    run_id=f"RUN-{len(mutations) + 3}",
                    previous_run_id=None,
                    nodeids=None,
                    expected_source_sha256=original_source_sha256,
                    plan_sha256=plan_sha256,
                    tests_sha256=tests_sha256,
                    require_pass=False,
                )
                if _run_passed(restored):
                    evidence = DefectProof(
                        baseline=baseline,
                        mutation=patch,
                        injected_failure=run.model_copy(update={"source_commit_sha": None}),
                        restored=restored,
                    )
        source_after = _source_snapshot(ctx.workspace, _approved_inputs(ctx).source)
        if source_after != source_before:
            raise GateError("tracked product source changed during mutation analysis")
        mutation_report = MutationReport(
            plan_sha256=plan_sha256,
            source_sha256=original_source_sha256,
            tests_sha256=tests_sha256,
            results=results,
            defect_proof=evidence,
            source_files={path: content.decode("utf-8") for path, content in source_before.items()},
        )
        after_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if after_sha != base_sha or pending:
            raise GateError("workspace changed during mutation analysis; evidence discarded")
        changes = [FileChange(path=MUTATION_FILE, content=render_mutations(mutation_report))]
        if evidence is not None:
            changes.append(
                FileChange(path=DEFECT_PROOF_FILE, content=render_defect_proof(evidence))
            )
        elif (ctx.workspace.root / DEFECT_PROOF_FILE).exists():
            # An older probe's proof bound other inputs; never leave it beside new evidence.
            changes.append(FileChange(path=DEFECT_PROOF_FILE, content=None))
        commit = ctx.workspace.save(
            changes, ctx.author, "Analyze test strength with bounded mutations"
        )
        killed = sum(item.outcome == "killed" for item in results)
        survived = sum(item.outcome == "survived" for item in results)
        score = mutation_score(killed, survived)
        score_text = "not scored" if score is None else f"{score:.2f}"
        proof = "with a complete defect proof" if evidence is not None else "without a defect proof"
        return PhaseOutcome(
            summary=(
                f"Analyzed {len(results)} bounded source mutations {proof}: "
                f"{killed} killed, {survived} survived, score {score_text}. "
                "No tracked product source was changed."
            ),
            commit=commit,
        )

    async def _run_all_tests(self, ctx: PhaseContext) -> PhaseOutcome:
        """Run the complete current suite once and append honest linked evidence."""
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        if _source_only_change(ctx, inputs):
            return await self._run_all_after_source_change(ctx, inputs)
        if _plan_superseded(ctx, inputs):
            try:
                return await self._run_all_after_source_change(ctx, inputs)
            except GateError as exc:
                raise GateError(
                    f"the existing tests do not fit the changed inputs ({exc}); use "
                    "'Regenerate tests' to plan and write them again"
                ) from exc
        plan = _load_current_plan(ctx, inputs)
        tests = _current_test_files(ctx.workspace)
        _checked_revision_suite(ctx, plan, tests, inputs)
        previous = _load_current_sequence(ctx.workspace)
        authenticate_evidence(ctx.workspace, plan, previous)
        test_bytes = {path: content.encode() for path, content in tests.items()}
        if previous.runs[-1].plan_sha256 != canonical_sha256(plan) or (
            previous.runs[-1].tests_sha256 != fingerprint(test_bytes)
        ):
            raise GateError("the test plan or files changed after the recorded test evidence")
        latest_input = newest_commit(ctx.workspace, "src", "pyproject.toml")
        if latest_input is None:
            raise GateError("no approved input commit exists to bind the manual rerun")
        trigger = latest_input.sha
        if len(previous.runs) >= 20:
            if previous.trigger == "manual_rerun":
                raise GateError(
                    "this reviewed rerun sequence reached 20 attempts; stop and review the evidence"
                )
            rolled = True
            runs: list[RunEvidence] = []
            previous_id = None
            supersedes: str | None = hashlib.sha256(
                ctx.workspace.read(REPORT_FILE).encode()
            ).hexdigest()
        else:
            rolled = False
            runs = [*previous.runs]
            previous_id = runs[-1].id
            supersedes = previous.supersedes_report_sha256
        # An appended attempt keeps the sequence's own trigger (None for initial and
        # test-revision sequences) and runs against the source commit its records already bind.
        trigger_commit_sha = trigger if rolled else previous.trigger_commit_sha
        source_commit_sha = trigger if rolled else (previous.runs[-1].source_commit_sha or trigger)
        plan_sha256 = canonical_sha256(plan)
        tests_sha256 = fingerprint(test_bytes)
        run_id = f"RUN-{len(runs) + 1}"
        with staged_workspace(ctx.workspace, test_bytes) as staged:
            run = await self._run_rerun(
                ctx,
                staged,
                plan,
                inputs,
                run_id=run_id,
                previous_run_id=previous_id,
                selected_nodeids=None,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                source_commit_sha=source_commit_sha,
            )
        runs.append(run)
        if ctx.workspace.history(limit=1)[0].sha != base_sha or ctx.workspace.uncommitted_changes():
            raise GateError("workspace changed while running the complete test suite")
        final = run.id if _run_passed(run) else None
        sequence = RunSequence(
            id=_next_sequence_id(previous.id) if rolled else previous.id,
            trigger="manual_rerun" if rolled else previous.trigger,
            trigger_commit_sha=trigger_commit_sha,
            supersedes_report_sha256=supersedes,
            runs=runs,
            final_full_run_id=final,
        )
        # The plan is unchanged, so the evidence commit records only the report; the guard
        # authenticates the plan through its own history and the report's plan hash.
        commit = ctx.workspace.save(
            [FileChange(path=REPORT_FILE, content=render_run(sequence))],
            ctx.author,
            "Run all tests without regenerating the suite",
        )
        if final is not None:
            return PhaseOutcome(
                summary=(
                    "Ran the complete unchanged test suite once; it passed and the linked "
                    "evidence was committed."
                ),
                commit=commit,
            )
        report = _completed_report(run)
        status = report.status if report is not None else "execution error"
        return PhaseOutcome(
            summary=(
                f"Ran the complete unchanged test suite once ({status}); the honest non-passing "
                "evidence was committed and is not a final success."
            ),
            commit=commit,
            questions=["Review the persisted failure evidence before choosing the next action."],
        )

    async def _run_all_after_source_change(
        self, ctx: PhaseContext, inputs: _ApprovedInputs
    ) -> PhaseOutcome:
        """Run the unchanged suite against changed source (requirements, design, plan equal).

        Found in the P1-P7 walkthrough: after an accepted code change with green tests no
        action could re-run the suite. The plan is rebound to the current inputs, the suite is
        statically re-checked against the new code, run once in isolation and committed with
        the plan as a new sequence; no model is called and no test file changes.
        """
        base_sha = ctx.workspace.history(limit=1)[0].sha
        try:
            previous_plan = load_test_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current test plan is invalid: {exc}") from exc
        retargeted = _retargeted_plan(previous_plan, inputs.code)
        if retargeted is None:
            raise GateError(
                "the existing tests no longer fit the changed code: a scenario's code no longer "
                "exists; update the tests to plan them again"
            )
        plan = retargeted.model_copy(update={"inputs": inputs.fingerprints})
        tests = _current_test_files(ctx.workspace)
        _checked_revision_suite(ctx, plan, tests, inputs)
        previous = _load_current_sequence(ctx.workspace)
        source_commit = newest_commit(ctx.workspace, "src", "pyproject.toml")
        if source_commit is None:
            raise GateError("no approved input commit exists to bind the test run")
        test_bytes = {path: content.encode() for path, content in tests.items()}
        plan_sha256 = canonical_sha256(plan)
        tests_sha256 = fingerprint(test_bytes)
        with staged_workspace(ctx.workspace, test_bytes) as staged:
            run = await self._run_rerun(
                ctx,
                staged,
                plan,
                inputs,
                run_id="RUN-1",
                previous_run_id=None,
                selected_nodeids=None,
                plan_sha256=plan_sha256,
                tests_sha256=tests_sha256,
                source_commit_sha=source_commit.sha,
            )
        if ctx.workspace.history(limit=1)[0].sha != base_sha or ctx.workspace.uncommitted_changes():
            raise GateError("workspace changed while running the complete test suite")
        final = run.id if _run_passed(run) else None
        sequence = RunSequence(
            id=_next_sequence_id(previous.id),
            trigger="manual_rerun",
            trigger_commit_sha=source_commit.sha,
            supersedes_report_sha256=hashlib.sha256(
                ctx.workspace.read(REPORT_FILE).encode()
            ).hexdigest(),
            runs=[run],
            final_full_run_id=final,
        )
        commit = ctx.workspace.save(
            [
                FileChange(path=PLAN_FILE, content=render_plan(plan)),
                FileChange(path=REPORT_FILE, content=render_run(sequence)),
            ],
            ctx.author,
            "Run all tests against the changed code",
        )
        if final is not None:
            return PhaseOutcome(
                summary="Ran the unchanged suite against the changed code; it passed.",
                commit=commit,
            )
        return PhaseOutcome(
            summary="Ran the unchanged suite against the changed code; it did not pass and the "
            "honest evidence was committed.",
            commit=commit,
            questions=[
                "Review the failing tests: the code change broke them (Send to code) or "
                "they need updating (Revise)."
            ],
        )

    async def _run_mutation_case(
        self,
        ctx: PhaseContext,
        plan: TestPlan,
        inputs: _ApprovedInputs,
        tests: dict[str, str],
        *,
        source_commit_sha: str | None,
        run_id: str,
        previous_run_id: str | None,
        nodeids: list[str] | None,
        expected_source_sha256: str,
        plan_sha256: str,
        tests_sha256: str,
        require_pass: bool,
        staged_source: dict[str, bytes] | None = None,
    ) -> RunEvidence:
        candidate_bytes = {path: content.encode() for path, content in tests.items()}
        source_bytes = staged_source or _source_snapshot(ctx.workspace, inputs.source)
        if fingerprint(source_bytes) != expected_source_sha256:
            raise GateError("mutation source fingerprint does not match the staged tree")
        started_at = datetime.now(UTC)
        try:
            with staged_workspace(ctx.workspace, candidate_bytes, source=source_bytes) as staged:
                report = sanitize_report(
                    await ctx.adapter.run_tests(staged, select=nodeids, branch_coverage=True)
                )
                execution: CompletedExecution | ExecutionError = CompletedExecution(report=report)
        except TestExecutionError as exc:
            execution = ExecutionError(
                stage=exc.stage,
                error_type=type(exc).__name__,
                message=exc.safe_message or "Test execution failed.",
                recovery=_execution_recovery(exc.stage),
            )
        finished_at = datetime.now(UTC)
        run = RunEvidence(
            id=run_id,
            kind="selected" if nodeids is not None else "full",
            previous_run_id=previous_run_id,
            selected_nodeids=nodeids or [],
            started_at=started_at,
            finished_at=finished_at,
            plan_sha256=plan_sha256,
            source_sha256=expected_source_sha256,
            tests_sha256=tests_sha256,
            source_commit_sha=source_commit_sha,
            execution=execution,
        )
        findings = (
            check_test_run(
                plan,
                run,
                inputs.code,
                expected_plan_sha256=plan_sha256,
                expected_tests_sha256=tests_sha256,
                expected_source_commit_sha=source_commit_sha or "",
            )
            if source_commit_sha is not None
            else []
        )
        run = run.model_copy(update={"findings": findings})
        if require_pass and not _run_passed(run):
            raise GateError("the mutation baseline did not pass on the approved source")
        return run

    async def _run_rerun(
        self,
        ctx: PhaseContext,
        staged: Path,
        plan: TestPlan,
        inputs: _ApprovedInputs,
        *,
        run_id: str,
        previous_run_id: str | None,
        selected_nodeids: list[str] | None,
        plan_sha256: str,
        tests_sha256: str,
        source_commit_sha: str,
        test_files: dict[str, str] | None = None,
    ) -> RunEvidence:
        started_at = datetime.now(UTC)
        try:
            report = sanitize_report(
                await ctx.adapter.run_tests(
                    staged,
                    select=selected_nodeids,
                    branch_coverage=True,
                )
            )
            execution: CompletedExecution | ExecutionError = CompletedExecution(report=report)
        except TestExecutionError as exc:
            execution = ExecutionError(
                stage=exc.stage,
                error_type=type(exc).__name__,
                message=exc.safe_message or "Test execution failed.",
                recovery=_execution_recovery(exc.stage),
            )
        finished_at = datetime.now(UTC)
        run = RunEvidence(
            id=run_id,
            kind="selected" if selected_nodeids is not None else "full",
            previous_run_id=previous_run_id,
            selected_nodeids=selected_nodeids or [],
            started_at=started_at,
            finished_at=finished_at,
            plan_sha256=plan_sha256,
            source_sha256=plan.inputs.source_sha256,
            tests_sha256=tests_sha256,
            source_commit_sha=source_commit_sha,
            execution=execution,
        )
        findings = check_test_run(
            plan,
            run,
            inputs.code,
            expected_plan_sha256=plan_sha256,
            expected_tests_sha256=tests_sha256,
            expected_source_commit_sha=source_commit_sha,
        )
        run = run.model_copy(update={"findings": findings})
        if not _run_passed(run):
            files = test_files if test_files is not None else _current_test_files(ctx.workspace)
            run = await self._diagnose(ctx, run, plan, files, inputs)
        return run

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        """Explain persisted P5 evidence without running, writing or approving anything."""
        inputs = _approved_inputs(ctx)
        plan = _load_current_plan(ctx, inputs)
        sequence = _load_current_sequence(ctx.workspace)
        mutation_text = _current_mutation_text(ctx.workspace, plan)
        task = _discussion_task(message, plan, sequence, inputs, ctx, mutation_text)
        result = await ctx.runner.run(DISCUSS, task, project_name=ctx.workspace.info.name)
        return result.output


def _current_mutation_text(workspace: Workspace, plan: TestPlan) -> str | None:
    """Mutation evidence for discussion, labelled historical when it binds other inputs."""
    if not (workspace.root / MUTATION_FILE).is_file():
        return None
    try:
        report = load_mutation_report(workspace)
    except ValueError:
        return "STALE OR INVALID: the persisted mutation report does not satisfy its contract."
    text = workspace.read(MUTATION_FILE)
    if mutation_report_is_current(workspace, plan, report):
        return text
    return (
        "HISTORICAL, NOT CURRENT EVIDENCE: this mutation report was produced for a different "
        "test plan, test suite or source tree and must not be described as current.\n" + text
    )


def _is_strength_request(instruction: str) -> bool:
    normalized = " ".join(instruction.casefold().split())
    return normalized in {"analyze test strength", "analyse test strength"}


def _is_rerun_failed(instruction: str) -> bool:
    normalized = " ".join(instruction.casefold().split())
    return normalized in {"re-run failed tests", "rerun failed tests", "run failed tests"}


def _is_follow_change(instruction: str) -> bool:
    """The generic 'Update the tests' request after an upstream change (Next step card)."""
    return "follows the approved change" in instruction


def _retargeted_plan(plan: TestPlan, code: CodeModel) -> TestPlan | None:
    """The plan with code targets that no longer exist moved to what still does: the same
    element in another file, else its class. None when a scenario keeps no target at all."""
    elements: dict[str, list[str]] = defaultdict(list)
    resolvable = set()
    for module in code.modules:
        for element in module_elements(module):
            elements[element].append(module.path)
            resolvable.add((module.path, element))
    scenarios = []
    for scenario in plan.scenarios:
        targets: list[CodeTarget] = []
        for target in scenario.code_targets:
            moved = target
            if (target.path, target.element) not in resolvable:
                cls = target.element.split(".", 1)[0]
                if elements.get(target.element):
                    moved = target.model_copy(update={"path": elements[target.element][0]})
                elif (target.path, cls) in resolvable:
                    moved = target.model_copy(update={"element": cls})
                elif elements.get(cls):
                    moved = CodeTarget(path=elements[cls][0], element=cls)
                else:
                    continue
            if moved not in targets:
                targets.append(moved)
        if scenario.automated and scenario.code_targets and not targets:
            return None
        scenarios.append(scenario.model_copy(update={"code_targets": targets}))
    return plan.model_copy(update={"scenarios": scenarios})


def _is_run_all(instruction: str) -> bool:
    normalized = " ".join(instruction.casefold().split())
    return normalized in {"run all tests", "run the full test suite", "run full test suite"}


def _load_current_sequence(workspace: Workspace) -> RunSequence:
    try:
        return load_run_sequence(workspace)
    except ValueError as exc:
        raise GateError(f"the current test-run evidence is invalid: {exc}") from exc


def _find_code_diagnosis(
    ctx: PhaseContext,
    sequence: RunSequence,
    diagnosis_id: str,
) -> tuple[RunEvidence, FailureDiagnosis]:
    for run in reversed(sequence.runs):
        for diagnosis in run.diagnoses:
            if diagnosis.id != diagnosis_id:
                continue
            if (
                diagnosis.recommendation.owner != "code"
                or diagnosis.recommendation.code_request is None
            ):
                raise GateError(f"diagnosis {diagnosis_id} is not a product-code fix request")
            return run, diagnosis
    raise GateError(f"the current test evidence has no diagnosis {diagnosis_id}")


def _render_code_fix(
    diagnosis: FailureDiagnosis,
    request: CodeFixRequest,
    run: RunEvidence,
) -> str:
    evidence = "\n".join(f"- {item}" for item in request.evidence)
    traces = ", ".join(request.trace_refs) or "none recorded"
    nodes = ", ".join(diagnosis.nodeids) or "no test node IDs"
    return "\n".join(
        [
            "Approved product fix requested from P5 testing evidence.",
            f"Diagnosis: {diagnosis.id}",
            f"Failed tests: {nodes}",
            f"Trace references: {traces}",
            f"Recorded source SHA-256: {request.source_sha256}",
            f"Recorded run: {run.id}",
            "Sanitized evidence:",
            evidence,
            "Requested correction:",
            request.instruction,
            "Change only approved product source and its deterministic metadata. "
            "Do not edit or weaken tests, and do not change requirements or design.",
        ]
    )


def _selectable_failed_nodeids(
    plan: TestPlan,
    failed: Sequence[TestCase],
) -> list[str]:
    planned = {
        f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"
        for scenario in plan.scenarios
        if scenario.automated and scenario.test_name is not None
    }
    selected: list[str] = []
    for item in failed:
        nodeid = getattr(item, "nodeid", "")
        if not isinstance(nodeid, str):
            continue
        try:
            validate_nodeids([nodeid])
        except ReportError:
            continue
        base = nodeid.split("[", 1)[0]
        if base in planned and nodeid not in selected:
            selected.append(nodeid)
    return selected[:300]


def _run_passed(run: RunEvidence) -> bool:
    report = _completed_report(run)
    return (
        report is not None
        and report.status == "passed"
        and not any(item.severity == "error" for item in run.findings)
    )


def _completed_report(run: RunEvidence) -> TestReport | None:
    if not isinstance(run.execution, CompletedExecution):
        return None
    return run.execution.report


def _next_sequence_id(previous: str) -> str:
    prefix, separator, number = previous.rpartition("-")
    if separator and prefix == "SEQ" and number.isdigit():
        return f"SEQ-{int(number) + 1}"
    return f"{previous}-rollover"


def _approved_inputs(ctx: PhaseContext) -> _ApprovedInputs:
    code_state = ctx.phases.get(Phase.CODE)
    if code_state is None or code_state.status is not Status.APPROVED:
        raise GateError("the code phase must be approved before test generation")
    pending = ctx.workspace.uncommitted_changes()
    if pending:
        raise GateError(f"workspace has uncommitted changes: {pending}")
    requirements = ctx.workspace.requirements()
    try:
        design = load_model(ctx.workspace)
        code_plan = load_plan(ctx.workspace)
    except (DesignModelError, ValueError) as exc:
        raise GateError(f"approved P4 inputs are invalid: {exc}") from exc
    if design is None:
        raise GateError("there is no approved design to test")
    source_paths = sorted(path for path in ctx.workspace.files() if path.startswith("src/"))
    source = {path: ctx.workspace.read(path) for path in source_paths}
    code = ctx.adapter.code_model(source)
    plan_findings = check_code_plan(code_plan, design, requirements)
    code_findings = check_code(code_plan, design, requirements, source, code)
    errors = blocking([*plan_findings, *code_findings])
    if errors:
        raise GateError(
            "approved P4 code is no longer structurally valid: "
            + "; ".join(f"{item.rule}: {item.message}" for item in errors)
        )
    return _ApprovedInputs(
        requirements=requirements,
        design=design,
        code_plan=code_plan,
        source=source,
        code=code,
        fingerprints=input_fingerprints(ctx.workspace, code_plan),
    )


def _source_snapshot(workspace: Workspace, source: dict[str, str]) -> dict[str, bytes]:
    """Return the exact path-bound source fingerprint input for isolated test execution."""
    return source_snapshot(workspace, {path: content.encode() for path, content in source.items()})


def _load_current_plan(ctx: PhaseContext, inputs: _ApprovedInputs) -> TestPlan:
    try:
        plan = load_test_plan(ctx.workspace)
    except ValueError as exc:
        raise GateError(f"the current test plan is invalid: {exc}") from exc
    if plan.inputs != inputs.fingerprints:
        raise GateError(
            "the current test plan is stale: approved inputs changed. Use Revise (for example "
            "'Regenerate tests') to plan and run the suite for the current inputs, or "
            "'Re-run failed tests' after a code-only fix."
        )
    return plan


def _only_source_differs(previous: InputFingerprints, current: InputFingerprints) -> bool:
    return (
        previous.source_sha256 != current.source_sha256
        and previous.requirements_sha256 == current.requirements_sha256
        and previous.design_sha256 == current.design_sha256
        and previous.code_plan_sha256 == current.code_plan_sha256
    )


def _plan_for_revision(ctx: PhaseContext, inputs: _ApprovedInputs) -> TestPlan:
    """The plan a test revision builds on: after a source-only change (an accepted code fix)
    the plan is unchanged and is rebound to the current inputs, as Run all does; otherwise it
    must be current."""
    if not _source_only_change(ctx, inputs):
        return _load_current_plan(ctx, inputs)
    try:
        plan = load_test_plan(ctx.workspace)
    except ValueError as exc:
        raise GateError(f"the current test plan is invalid: {exc}") from exc
    return plan.model_copy(update={"inputs": inputs.fingerprints})


def _source_only_change(ctx: PhaseContext, inputs: _ApprovedInputs) -> bool:
    """True when only `src/**`/`pyproject.toml` changed since the current test plan."""
    try:
        plan = load_test_plan(ctx.workspace)
    except ValueError:
        return False
    previous, current = plan.inputs, inputs.fingerprints
    return previous.source_sha256 != current.source_sha256 and not _plan_superseded(ctx, inputs)


def _plan_superseded(ctx: PhaseContext, inputs: _ApprovedInputs) -> bool:
    """True when requirements, design or the code plan changed since the current test plan.

    A source-only change keeps the plan: that is the code-fix path ("Re-run failed tests").
    """
    try:
        plan = load_test_plan(ctx.workspace)
    except ValueError:
        return False
    previous, current = plan.inputs, inputs.fingerprints
    return (
        previous.requirements_sha256 != current.requirements_sha256
        or previous.design_sha256 != current.design_sha256
        or previous.code_plan_sha256 != current.code_plan_sha256
    )


def _revised_plan(plan: TestPlan, files: dict[str, str], revision: TestRevision) -> TestPlan:
    try:
        return refreshed_plan(plan, files, revision.added_scenarios)
    except ValueError as exc:
        raise GateError(f"test revision is invalid: added scenarios break the plan: {exc}") from exc


def _current_test_files(workspace: Workspace) -> dict[str, str]:
    return current_test_files(workspace)


def _checked_revision_suite(
    ctx: PhaseContext,
    plan: TestPlan,
    files: dict[str, str],
    inputs: _ApprovedInputs,
) -> list[TestFinding]:
    exact = {path: content.encode() for path, content in files.items()}
    with staged_workspace(ctx.workspace, exact):
        pass
    findings = check_test_plan(
        plan,
        inputs.requirements,
        inputs.design,
        inputs.code_plan,
        inputs.code,
        inputs.fingerprints,
        ctx.conversation_entries,
        ctx.developer,
        exact,
    )
    findings += check_test_files(
        plan,
        files,
        ctx.workspace.trace_index(),
        inputs.code,
        allowed_imports=_dependency_imports(inputs.code_plan),
    )  # no type check here: it also guards runs of the unchanged suite (the pre-check types
    # the edited files of a revision; a draft types the whole new suite)
    errors = [item for item in findings if item.severity == "error"]
    if errors:
        details = "; ".join(_finding_text(item) for item in errors)
        raise GateError(f"test revision is invalid: {details}")
    return findings


def _discussion_task(
    message: str,
    plan: TestPlan,
    sequence: RunSequence,
    inputs: _ApprovedInputs,
    ctx: PhaseContext,
    mutation_text: str | None,
) -> str:
    terms = {
        match.group(0).casefold()
        for match in re.finditer(r"[A-Za-z_][A-Za-z0-9_.:/-]*", message)
        if len(match.group(0)) >= 3
    }
    scenarios = [
        scenario
        for scenario in plan.scenarios
        if _matches_terms(
            [
                scenario.id,
                scenario.title,
                scenario.action,
                scenario.target_file,
                scenario.test_name or "",
                *scenario.requirements,
                *scenario.use_cases,
                *scenario.design_refs,
                *(target.path for target in scenario.code_targets),
                *(target.element for target in scenario.code_targets),
            ],
            terms,
        )
    ]
    chosen = scenarios or list(plan.scenarios)
    test_paths = {scenario.target_file for scenario in chosen}
    source_paths = {target.path for scenario in chosen for target in scenario.code_targets}
    tests = {
        path: redact_secret_values(content[:8192])
        for path, content in _current_test_files(ctx.workspace).items()
        if path in test_paths
    }
    relevant_source = {
        path: redact_secret_values(inputs.source[path][:8192])
        for path in sorted(source_paths)
        if path in inputs.source
    }
    trace_refs = sorted(
        {
            reference
            for scenario in chosen
            for reference in [
                *scenario.requirements,
                *scenario.use_cases,
                *scenario.design_refs,
                *(item.requirement_id for item in scenario.acceptance),
            ]
        }
    )
    traces = [
        ref.model_dump(mode="json")
        for ref in ctx.workspace.trace_index().refs
        if set(ref.ids) & set(trace_refs)
    ]
    relevant_nodeids = {
        f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"
        for scenario in chosen
        if scenario.test_name is not None
    }
    reports = [_discussion_run(run, relevant_nodeids, source_paths) for run in sequence.runs]
    mutations = redact_secret_values(mutation_text[:32768]) if mutation_text is not None else "none"
    requirement_ids = ", ".join(trace_refs) or "none"
    return "\n\n".join(
        [
            "Read-only question. Do not return edits, tool calls or claims of a workspace change.",
            f"Approved requirements (relevant IDs: {requirement_ids}):\n"
            + render_requirements(inputs.requirements),
            "Approved design excerpt:\n" + design_json(inputs.design),
            "Current typed test plan:\n" + json.dumps(plan.model_dump(mode="json"), indent=2),
            "Relevant scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in chosen], indent=2),
            "Bounded relevant test excerpts:\n" + json.dumps(tests, indent=2),
            "Bounded relevant source excerpts:\n" + json.dumps(relevant_source, indent=2),
            "Relevant trace references:\n" + json.dumps(traces, indent=2),
            "Linked run evidence and bounded report records:\n" + json.dumps(reports, indent=2),
            "Latest bounded mutation evidence:\n" + mutations,
            f"Developer question:\n{redact_secret_values(message)}",
        ]
    )


def _discussion_run(
    run: RunEvidence,
    relevant_nodeids: set[str],
    source_paths: set[str],
) -> dict[str, object]:
    execution = run.execution
    if isinstance(execution, CompletedExecution):
        report = execution.report
        evidence: dict[str, object] = {
            "kind": "completed",
            "status": report.status,
            "duration_s": report.duration_s,
            "output_tail": redact_secret_values(report.output_tail[:2048]),
            "tests": [
                item.model_dump(mode="json")
                for item in report.tests
                if item.nodeid.split("[", 1)[0] in relevant_nodeids
            ][:64],
            "coverage": {
                path: rate for path, rate in report.coverage.items() if path in source_paths
            },
            "coverage_details": {
                path: detail.model_dump(mode="json")
                for path, detail in report.coverage_details.items()
                if path in source_paths
            },
        }
    else:
        evidence = execution.model_dump(mode="json")
    return {
        "id": run.id,
        "kind": run.kind,
        "selected_nodeids": run.selected_nodeids,
        "execution": evidence,
        "findings": [item.model_dump(mode="json") for item in run.findings][:64],
        "diagnoses": [item.model_dump(mode="json") for item in run.diagnoses][:64],
    }


def _revision_task(
    instruction: str,
    plan: TestPlan,
    files: dict[str, str],
    inputs: _ApprovedInputs,
) -> str:
    return "\n\n".join(
        [
            "Prepare one hash-guarded test-only revision for this developer instruction:\n"
            + instruction,
            # compact plan; no code contract (the AST of the same sources shown below): the task
            # reached 394 000 characters in the habit-tracker walkthrough
            "Current approved test plan:\n" + plan.model_dump_json(),
            "Current managed test files:\n" + json.dumps(files, indent=2),
            f"Approved requirements:\n{render_requirements(inputs.requirements)}",
            f"Approved design:\n{design_json(inputs.design)}",
            "Approved product source (the public API the tests may use):\n"
            + json.dumps(inputs.source, indent=2),
            "Return complete full-file edits with exact current hashes, explicit oracle and trace "
            "impact, and every conservatively affected pytest node ID. To add a test for behaviour "
            "the plan does not yet cover, also return its scenario in added_scenarios with a "
            "source-backed oracle and exact traces (its id is a placeholder; P5 assigns the next "
            "TST id), and add the matching test function with its @trace tag.",
        ]
    )


def _matches_terms(values: list[str], terms: set[str]) -> bool:
    return any(term in value.casefold() for value in values for term in terms)


def _finalize_scenarios(drafts: list[TestScenarioDraft]) -> list[TestScenario]:
    levels = {"unit": 0, "integration": 1, "system": 2, "acceptance": 3}
    ordered = sorted(
        drafts,
        key=lambda item: (
            levels[item.level],
            item.target_file,
            item.test_name or "",
            item.title,
        ),
    )
    return [
        TestScenario(id=f"TST-{index}", **item.model_dump())
        for index, item in enumerate(ordered, start=1)
    ]


def _test_plan(
    inputs: _ApprovedInputs,
    scenarios: list[TestScenario],
    files: dict[str, bytes],
) -> TestPlan:
    managed = [
        ManagedTestFile(
            path=path,
            sha256=hashlib.sha256(content).hexdigest(),
            origin="generated",
        )
        for path, content in sorted(files.items())
    ]
    return TestPlan(
        package=inputs.code_plan.package,
        inputs=inputs.fingerprints,
        scenarios=scenarios,
        managed_files=managed,
    )


def _writer_groups(
    scenarios: list[TestScenario],
) -> list[tuple[str, list[TestScenario]]]:
    grouped: dict[str, list[TestScenario]] = defaultdict(list)
    for scenario in scenarios:
        if scenario.automated:
            grouped[scenario.target_file].append(scenario)
    levels = {"unit": 0, "integration": 1, "system": 2, "acceptance": 3}
    return sorted(
        grouped.items(),
        key=lambda item: (min(levels[scenario.level] for scenario in item[1]), item[0]),
    )


def _planning_task(inputs: _ApprovedInputs, ctx: PhaseContext, traceable: set[str]) -> str:
    inventory = build_inventory(
        inputs.requirements,
        inputs.design,
        inputs.code_plan,
        inputs.code,
    )
    # Every mapped design reference becomes a required `@trace` id of the test, so the planner
    # only sees references the trace index can resolve (actors carry no trace tag).
    inventory = replace(
        inventory,
        design_refs=tuple(item for item in inventory.design_refs if item in traceable),
    )
    conversation = [
        {"index": index, **entry.model_dump(mode="json")}
        for index, entry in enumerate(ctx.conversation_entries)
        if entry.role == "user" and entry.author == ctx.developer.name
    ]
    return "\n\n".join(
        [
            "Create a complete source-backed test plan from these approved contracts.",
            f"Approved requirements:\n{render_requirements(inputs.requirements)}",
            f"Approved design:\n{design_json(inputs.design)}",
            f"Approved CodePlan:\n{inputs.code_plan.model_dump_json(indent=2)}",
            # Compact JSON: the indented CodeModel was the largest planner input section.
            f"Approved CodeModel:\n{inputs.code.model_dump_json()}",
            "Approved test inventory:\n" + json.dumps(inventory.__dict__, indent=2),
            _forbidden_private_api_text(
                [item for item in inputs.code.modules if item.path.startswith("src/")]
            ).replace("for this file", "across the approved code"),
            ORACLE_CONTRACT,
            f"Input fingerprints:\n{inputs.fingerprints.model_dump_json(indent=2)}",
            "Exact developer testing entries:\n" + json.dumps(conversation, indent=2),
        ]
    )


TRACE_CONTRACT = """\
Trace contract (checked mechanically):
- Add one adjacent `# @trace -> ...` tag per test definition containing every scenario
  requirement id, acceptance requirement id, use-case id and design reference verbatim.
- Design references such as `sequence:name`, `class:Name` or `D-1` are trace ids and must be
  copied exactly as they appear in the scenario; do not prefix them with `design:`.
- Use no other trace ids. The approved trace index defines requirements, use cases and
  decisions; unknown ids are dangling references and fail the build.
- Assertions must come from the oracle text. Never store a result in a variable and compare
  that same variable to the same call: expected values copied from the current implementation
  output are rejected as unsourced snapshots."""


def _plan_correction_task(
    task: str, decision: TestPlanningOutput, findings: list[TestFinding]
) -> str:
    feedback = "\n".join(
        f"- {item.rule} ({item.scenario_id or 'plan'}): {item.message}" for item in findings
    )
    return (
        f"{task}\n\nYour previous test planning answer:\n"
        f"{decision.model_dump_json(indent=2)}\n\n"
        "Return the complete corrected answer after fixing every listed finding. Keep every valid "
        "scenario. For an `unmapped-oracle-source` finding, either map that exact design reference "
        "in the scenario's `design_refs` or remove it from the oracle sources. For an "
        "`untraceable-reference` finding, remove that reference from the scenario (and from its "
        "oracle sources); keep the use case or sequence that already covers the behaviour. Do not "
        "drop valid coverage:\n"
        f"{feedback}"
    )


def _writer_task(
    path: str,
    scenarios: list[TestScenario],
    inputs: _ApprovedInputs,
) -> str:
    requirement_ids = {
        *(reference for scenario in scenarios for reference in scenario.requirements),
        *(reference.requirement_id for scenario in scenarios for reference in scenario.acceptance),
    }
    requirements = inputs.requirements.model_copy(
        update={
            "requirements": [
                item for item in inputs.requirements.requirements if item.id in requirement_ids
            ]
        }
    )
    target_paths = {target.path for scenario in scenarios for target in scenario.code_targets}
    modules = [item for item in inputs.code.modules if item.path in target_paths]
    source = {
        target: inputs.source[target] for target in sorted(target_paths) if target in inputs.source
    }
    return "\n\n".join(
        [
            f"Write exactly one candidate test file at {path}.",
            f'The returned `path` field must be exactly "{path}" (same directories and '
            "filename). Do not shorten it, drop a directory segment or rename the file.",
            "Mapped scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in scenarios], indent=2),
            "Exact required trace tag for every test definition in this file:\n"
            + _trace_contract_text(scenarios),
            f"Relevant approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design:\n{design_json(_design_slice(inputs.design, scenarios))}",
            "Relevant approved code contract:\n"
            + inputs.code.model_copy(update={"modules": modules}).model_dump_json(indent=2),
            "Relevant approved source surfaces:\n" + json.dumps(source, indent=2),
            "Public surface of every product module (use exactly these names):\n"
            + _project_surface(inputs.code),
            _approved_imports_text(inputs),
            _forbidden_private_api_text(modules),
            TRACE_CONTRACT,
            "Return the exact requested path and complete source; do not return any other file.",
        ]
    )


def _review_task(
    path: str,
    content: str,
    scenarios: list[TestScenario],
    deterministic_findings: tuple[TestFinding, ...],
    inputs: _ApprovedInputs,
) -> str:
    scenario_ids = {scenario.id for scenario in scenarios}
    requirement_ids = {
        *(reference for scenario in scenarios for reference in scenario.requirements),
        *(reference.requirement_id for scenario in scenarios for reference in scenario.acceptance),
    }
    requirements = inputs.requirements.model_copy(
        update={
            "requirements": [
                item for item in inputs.requirements.requirements if item.id in requirement_ids
            ]
        }
    )
    target_paths = {target.path for scenario in scenarios for target in scenario.code_targets}
    modules = [item for item in inputs.code.modules if item.path in target_paths]
    source = {
        target: inputs.source[target] for target in sorted(target_paths) if target in inputs.source
    }
    relevant_findings = [
        item.model_dump(mode="json")
        for item in deterministic_findings
        if item.path == path or item.scenario_id in scenario_ids
    ]
    return "\n\n".join(
        [
            f"Review exactly one candidate test file at {path}. "
            "Return findings only; never edit it.",
            "Mapped scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in scenarios], indent=2),
            "Existing deterministic findings:\n" + json.dumps(relevant_findings, indent=2),
            f"Relevant approved requirements:\n{render_requirements(requirements)}",
            "Relevant approved design:\n" + design_json(_design_slice(inputs.design, scenarios)),
            "Relevant approved code contract:\n"
            + inputs.code.model_copy(update={"modules": modules}).model_dump_json(indent=2),
            "Relevant approved source surfaces:\n" + json.dumps(source, indent=2),
            "Candidate source:\n" + content,
        ]
    )


def _project_surface(code: CodeModel) -> str:
    """Every public class, enum value, attribute and signature of the product, compact.

    Found in the group-chat end-to-end run: tests guessed `Language.ENGLISH` and
    `MessageView.author_id` because the real names lived in modules no scenario targeted."""
    lines: list[str] = []
    for module in sorted(code.modules, key=lambda item: item.path):
        public = [cls for cls in module.classes if not cls.name.startswith("_")]
        functions = [f for f in module.functions if f.visibility == "public"]
        if not public and not functions:
            continue
        lines.append(f"{module.name} ({module.path}):")
        for cls in public:
            if cls.is_enum:
                values = ", ".join(a.name for a in cls.attributes if not a.name.startswith("_"))
                lines.append(f"  class {cls.name}(Enum): {values}")
                continue
            bases = f"({', '.join(cls.bases)})" if cls.bases else ""
            lines.append(f"  class {cls.name}{bases}:")
            for attribute in cls.attributes:
                if attribute.visibility == "public":
                    lines.append(f"    {attribute.name}: {attribute.annotation or 'object'}")
            for method in cls.methods:
                if method.visibility == "public" or method.name == "__init__":
                    lines.append(f"    {_signature(method)}")
        for function in functions:
            lines.append(f"  {_signature(function)}")
    return "\n".join(lines)


def _signature(function: Function) -> str:
    params = ", ".join(
        f"{p.name}: {p.annotation}" if p.annotation else p.name for p in function.params
    )
    returns = f" -> {function.returns}" if function.returns else ""
    return f"{function.name}({params}){returns}"


def _edit_task(
    path: str,
    content: str,
    scenarios: list[TestScenario],
    findings: list[TestFinding],
    inputs: _ApprovedInputs,
) -> str:
    target_paths = {target.path for scenario in scenarios for target in scenario.code_targets}
    source = {
        target: inputs.source[target] for target in sorted(target_paths) if target in inputs.source
    }
    modules = [item for item in inputs.code.modules if item.path in target_paths]
    current_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return "\n\n".join(
        [
            f"Repair exactly one candidate test file at {path}.",
            f"Expected current SHA-256: {current_sha256}",
            "Mapped scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in scenarios], indent=2),
            "Exact required trace tag for every test definition in this file:\n"
            + _trace_contract_text(scenarios),
            "Errors to repair:\n"
            + json.dumps([item.model_dump(mode="json") for item in findings], indent=2),
            "Relevant approved source surfaces:\n" + json.dumps(source, indent=2),
            "Public surface of every product module (use exactly these names):\n"
            + _project_surface(inputs.code),
            _approved_imports_text(inputs),
            _forbidden_private_api_text(modules),
            "Current candidate source:\n" + content,
            "Return the exact path, expected current hash and complete repaired source only.",
        ]
    )


def _trace_contract_text(scenarios: list[TestScenario]) -> str:
    """The exact trace ids each generated test definition must carry."""
    lines: list[str] = []
    for scenario in scenarios:
        if not scenario.automated or scenario.test_name is None:
            continue
        references = sorted(
            {
                *scenario.requirements,
                *scenario.use_cases,
                *scenario.design_refs,
                *(item.requirement_id for item in scenario.acceptance),
            }
        )
        if references:
            lines.append(f"- {scenario.test_name}: # @trace -> {', '.join(references)}")
        else:
            lines.append(f"- {scenario.test_name}: no trace tag is required")
    return "\n".join(lines) if lines else "- no automated test definitions in this file"


def _untraceable_findings(scenarios: list[TestScenario], traceable: set[str]) -> list[TestFinding]:
    """Reject trace references no `@trace` tag can carry before any writer call.

    `check_test_files` requires every mapped reference of an automated scenario as a test trace
    tag but reports tags the trace index cannot resolve as dangling; such a scenario could never
    pass both checks (for example `actor:Librarian`, which diagrams render without a tag).
    """
    found: list[TestFinding] = []
    for scenario in scenarios:
        if not scenario.automated:
            continue
        references = {
            *scenario.requirements,
            *scenario.use_cases,
            *scenario.design_refs,
            *(item.requirement_id for item in scenario.acceptance),
        }
        for reference in sorted(references - traceable):
            found.append(
                TestFinding(
                    rule="untraceable-reference",
                    severity="error",
                    message=(
                        f"{reference} is not defined in the approved trace index, so no test "
                        "@trace tag can carry it; remove it from this scenario"
                    ),
                    scenario_id=scenario.id,
                    path=scenario.target_file,
                    trace_ref=reference,
                )
            )
    return found


def _finding_path(
    finding: TestFinding,
    plan: TestPlan,
    files: dict[str, str],
) -> str | None:
    if finding.path in files:
        return finding.path
    if finding.scenario_id is not None:
        scenario = next(
            (item for item in plan.scenarios if item.id == finding.scenario_id),
            None,
        )
        if scenario is not None and scenario.target_file in files:
            return scenario.target_file
    return None


def _forbidden_private_api_text(modules: list[ModuleModel]) -> str:
    """Exact private names the static checker rejects when a test reaches them.

    A class-private `__name` is listed in its name-mangled spelling `_Class__name`, which is the
    only way a test could reach it and is exactly what the `private-api` check reports.
    """
    names: set[str] = set()
    for module in modules:
        for cls in module.classes:
            for member in [*(item.name for item in cls.attributes), *(m.name for m in cls.methods)]:
                if member.startswith("__") and not member.endswith("__"):
                    names.add(f"{cls.name}._{cls.name.lstrip('_')}{member}")
                elif member.startswith("_") and not member.startswith("__"):
                    names.add(f"{cls.name}.{member}")
    if not names:
        return "Forbidden private product APIs for this file: none in the relevant source."
    return (
        "Forbidden private product APIs for this file (never reference these in tests; "
        "use the approved public operation instead):\n" + json.dumps(sorted(names), indent=2)
    )


def _dependency_imports(code_plan: CodePlan) -> frozenset[str]:
    """Declared project dependencies the test image installs and tests may import directly."""
    return dependency_imports([item.requirement for item in code_plan.dependencies])


def _approved_imports_text(inputs: _ApprovedInputs) -> str:
    """The exact import roots the deterministic checker will accept for this suite."""
    approved = sorted(
        {"pytest", "unittest", inputs.code_plan.package}
        | set(_dependency_imports(inputs.code_plan))
    )
    return (
        "Approved third-party import roots for this suite (anything else is rejected; the "
        "standard library is always allowed):\n" + json.dumps(approved, indent=2)
    )


def _design_slice(design: DesignModel, scenarios: list[TestScenario]) -> DesignModel:
    references = {reference for scenario in scenarios for reference in scenario.design_refs}
    use_case_ids = {reference for scenario in scenarios for reference in scenario.use_cases}
    use_cases = [item for item in design.use_cases if item.id in use_case_ids]
    actor_names = {actor for item in use_cases for actor in item.actors}
    class_names = {
        reference.removeprefix("class:")
        for reference in references
        if reference.startswith("class:")
    }
    class_names |= {
        target.element.split(".", 1)[0]
        for scenario in scenarios
        for target in scenario.code_targets
    }
    component_names = {
        reference.removeprefix("component:")
        for reference in references
        if reference.startswith("component:")
    }
    components = [
        item
        for item in design.components
        if item.name in component_names or set(item.classes) & class_names
    ]
    component_names |= {item.name for item in components}
    return DesignModel(
        version=design.version,
        actors=[item for item in design.actors if item.name in actor_names],
        use_cases=use_cases,
        classes=[item for item in design.classes if item.name in class_names],
        relations=[
            item
            for item in design.relations
            if item.source in class_names and item.target in class_names
        ],
        sequences=[
            item
            for item in design.sequences
            if f"sequence:{item.name}" in references or item.use_case in use_case_ids
        ],
        components=components,
        nodes=[
            item
            for item in design.nodes
            if f"node:{item.name}" in references or set(item.hosts) & component_names
        ],
        decisions=[item for item in design.decisions if item.id in references],
    )


def _finding_text(finding: TestFinding) -> str:
    context = finding.scenario_id or finding.path or finding.trace_ref or "plan"
    return f"{finding.rule} ({context}): {finding.message}"


def _execution_recovery(stage: str) -> str:
    return {
        "daemon": "Start or restore Docker access, then retry the full test run.",
        "image_build": "Restore the isolated test-image build, then retry the full test run.",
        "container_run": "Restore sandbox execution, then retry the full test run.",
        "report_parse": "Inspect the sandbox reporter configuration, then retry the full test run.",
    }[stage]
