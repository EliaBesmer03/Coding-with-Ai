"""P5 test-agent planning and in-memory writer slice."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from aise.adapters import CodeModel, TestExecutionError
from aise.core import AgentSpec, ModelRole
from aise.phases.codegen import CodePlan, load_plan
from aise.phases.codegen import check_plan as check_code_plan
from aise.phases.codegen.checks import check_code
from aise.phases.design.agent import design_json
from aise.phases.design.model import DesignModel, DesignModelError, load_model
from aise.phases.testing.checks import check_test_files
from aise.phases.testing.diagnosis import (
    DiagnosisDraft,
    DiagnosisOutput,
    deterministic_diagnosis,
    diagnosis_task,
    failure_groups,
    sanitize_report,
    trusted_diagnosis,
)
from aise.phases.testing.models import (
    AcceptanceRef,
    CodeTarget,
    CompletedExecution,
    ExecutionError,
    FailureDiagnosis,
    InputFingerprints,
    ManagedTestFile,
    Oracle,
    RunEvidence,
    RunSequence,
    Sha256,
    ShortText,
    TestFinding,
    TestLevel,
    TestPlan,
    TestScenario,
)
from aise.phases.testing.planning import build_inventory, check_test_plan
from aise.phases.testing.render import (
    PLAN_FILE,
    REPORT_FILE,
    render_acceptance,
    render_plan,
    render_run,
)
from aise.phases.testing.reporting import check_test_run
from aise.phases.testing.staging import (
    canonical_sha256,
    fingerprint,
    input_fingerprints,
    staged_workspace,
)
from aise.store import ArtifactKind, FileChange
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import GateError, Phase, PhaseContext, PhaseOutcome, Status

PLANNER = AgentSpec(name="test-planner", prompt="testing/plan", role=ModelRole.REASONING)
WRITER = AgentSpec(name="test-writer", prompt="testing/write", role=ModelRole.CODING)
REVIEWER = AgentSpec(name="test-reviewer", prompt="testing/review", role=ModelRole.REASONING)
EDITOR = AgentSpec(name="test-editor", prompt="testing/edit", role=ModelRole.CODING)
DIAGNOSTICIAN = AgentSpec(
    name="test-diagnostician",
    prompt="testing/diagnose",
    role=ModelRole.REASONING,
)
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
    target_file: ShortText
    test_name: ShortText | None = None
    manual_reason: ShortText | None = None


class TestPlanningOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    scenarios: list[TestScenarioDraft] = Field(default_factory=list, max_length=300)
    questions: list[ShortText] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def _decision(self) -> "TestPlanningOutput":
        if bool(self.scenarios) == bool(self.questions):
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


class TestAgent:
    phase = Phase.TESTS
    __test__: ClassVar[bool] = False

    def __init__(self) -> None:
        self.candidate: TestDraft | None = None

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        candidate = await self._generate(ctx)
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
            return PhaseOutcome(
                summary="The proposed test plan is not yet trustworthy:\n" + details,
                questions=["Resolve the listed test-plan findings before generation continues."],
            )
        return await self._execute_and_persist(ctx, candidate)

    async def _execute_and_persist(
        self,
        ctx: PhaseContext,
        candidate: TestDraft,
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
            diagnoses = await self._diagnose(
                ctx,
                run,
                candidate.plan,
                candidate.files,
                current_inputs,
            )
            run = run.model_copy(update={"diagnoses": diagnoses})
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
        commit = ctx.workspace.save(changes, ctx.author, "Generate and run test suite")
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
            expected_ids = {group.id for group in ambiguous}
            returned_ids = [item.group_id for item in response.diagnoses]
            if len(returned_ids) != len(set(returned_ids)) or set(returned_ids) != expected_ids:
                raise ValueError(
                    "diagnostician must return exactly one diagnosis per failure group"
                )
            drafts = {item.group_id: item for item in response.diagnoses}

        diagnoses: list[FailureDiagnosis] = []
        for index, group in enumerate(groups, start=1):
            diagnosis_id = f"DIA-{index}"
            if group in deterministic:
                diagnoses.append(deterministic_diagnosis(diagnosis_id, group))
            else:
                diagnoses.append(
                    trusted_diagnosis(
                        diagnosis_id,
                        group,
                        drafts[group.id],
                        plan,
                        run.source_sha256,
                    )
                )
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
        for path, content in draft.files.items():
            scenarios = scenarios_by_path[path]
            review = await ctx.runner.run_structured(
                REVIEWER,
                _review_task(path, content, scenarios, draft.findings, inputs),
                TestReview,
                project_name=ctx.workspace.info.name,
            )
            scenario_ids = {item.id for item in scenarios}
            for finding in review.findings:
                if finding.path is not None and finding.path != path:
                    raise ValueError(
                        f"test reviewer returned finding for {finding.path}; expected {path}"
                    )
                if finding.scenario_id is not None and finding.scenario_id not in scenario_ids:
                    raise ValueError(
                        "test reviewer returned a finding for an unmapped scenario: "
                        f"{finding.scenario_id}"
                    )
                reviewed.append(finding.model_copy(update={"path": path}))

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
        for path in files:
            errors = errors_by_path.get(path, [])
            if not errors:
                continue
            current = files[path]
            current_sha256 = hashlib.sha256(current.encode("utf-8")).hexdigest()
            edit = await ctx.runner.run_structured(
                EDITOR,
                _edit_task(path, current, scenarios_by_path[path], errors, inputs),
                TestEdit,
                project_name=ctx.workspace.info.name,
            )
            if edit.path != path:
                raise ValueError(f"test editor returned {edit.path}; expected {path}")
            if edit.expected_sha256 != current_sha256:
                raise ValueError(f"test editor used a stale hash for {path}")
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
        findings += check_test_files(plan, files, ctx.workspace.trace_index(), inputs.code)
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

    async def _generate(self, ctx: PhaseContext) -> TestDraft:
        base_sha = ctx.workspace.history(limit=1)[0].sha
        inputs = _approved_inputs(ctx)
        existing = sorted(ctx.workspace.files(ArtifactKind.TEST))
        if existing:
            return TestDraft(
                base_sha=base_sha,
                plan=None,
                files={},
                questions=(
                    "Existing test content must be explicitly adopted and mapped before "
                    "P5 writes or runs it: " + ", ".join(existing),
                ),
            )

        task = _planning_task(inputs, ctx)
        decision = await ctx.runner.run_structured(
            PLANNER,
            task,
            TestPlanningOutput,
            project_name=ctx.workspace.info.name,
        )
        if decision.questions:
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
        if findings:
            return TestDraft(
                base_sha=base_sha,
                plan=provisional,
                files={},
                findings=tuple(findings),
            )

        files: dict[str, str] = {}
        grouped = _writer_groups(scenarios)
        for path, selected in grouped:
            response = await ctx.runner.run_structured(
                WRITER,
                _writer_task(path, selected, inputs),
                GeneratedTestFile,
                project_name=ctx.workspace.info.name,
            )
            if response.path != path:
                raise ValueError(f"test writer returned {response.path}; expected {path}")
            files[path] = response.content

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
        findings += check_test_files(plan, files, ctx.workspace.trace_index(), inputs.code)
        return TestDraft(
            base_sha=base_sha,
            plan=plan,
            files=files,
            findings=tuple(findings),
        )

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        raise GateError("test revisions are introduced after the in-memory generation slice")

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        raise GateError("test discussion is introduced with persisted P5 evidence")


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
    errors = [item for item in [*plan_findings, *code_findings] if item.severity == "error"]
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


def _planning_task(inputs: _ApprovedInputs, ctx: PhaseContext) -> str:
    inventory = build_inventory(
        inputs.requirements,
        inputs.design,
        inputs.code_plan,
        inputs.code,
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
            f"Approved CodeModel:\n{inputs.code.model_dump_json(indent=2)}",
            "Approved test inventory:\n" + json.dumps(inventory.__dict__, indent=2),
            f"Input fingerprints:\n{inputs.fingerprints.model_dump_json(indent=2)}",
            "Exact developer testing entries:\n" + json.dumps(conversation, indent=2),
        ]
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
            "Mapped scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in scenarios], indent=2),
            f"Relevant approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design:\n{design_json(_design_slice(inputs.design, scenarios))}",
            "Relevant approved code contract:\n"
            + inputs.code.model_copy(update={"modules": modules}).model_dump_json(indent=2),
            "Relevant approved source surfaces:\n" + json.dumps(source, indent=2),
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
    current_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return "\n\n".join(
        [
            f"Repair exactly one candidate test file at {path}.",
            f"Expected current SHA-256: {current_sha256}",
            "Mapped scenarios:\n"
            + json.dumps([item.model_dump(mode="json") for item in scenarios], indent=2),
            "Errors to repair:\n"
            + json.dumps([item.model_dump(mode="json") for item in findings], indent=2),
            "Relevant approved source surfaces:\n" + json.dumps(source, indent=2),
            "Current candidate source:\n" + content,
            "Return the exact path, expected current hash and complete repaired source only.",
        ]
    )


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
