"""P6 deployment agent: approved design + runtime contract → verified deployment artefacts.

Control flow is plain Python. The topology comes deterministically from the deployment diagram
(`baseline_plan`); the planner only adds requirement-backed smoke probes, README notes and
developer-accepted deviations; the reviewer adds semantic findings; the diagnostician explains a
failed verification. No model writes a deployment file. Call budget per operation: one planner
call (+ at most one repair), one reviewer call, at most one diagnosis. `Verify` and
`Regenerate from current inputs` use no model call.
"""

import datetime as dt
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from aise.adapters import ProjectSpec
from aise.adapters.sandbox import Sandbox
from aise.core import AgentSpec, ModelRole
from aise.phases.codegen import CodePlan, check_code, load_plan, load_runtime
from aise.phases.codegen import check_plan as check_code_plan
from aise.phases.deployment.checks import (
    check_artifacts,
    check_plan,
    consistency_matrix,
)
from aise.phases.deployment.inventory import (
    DeploymentInventory,
    baseline_plan,
    build_inventory,
    known_refs,
    prerender_findings,
)
from aise.phases.deployment.models import (
    AcceptedDeviation,
    ArtifactSource,
    CliProbe,
    CompletedVerification,
    ComposeTarget,
    DeployExecutionError,
    DeployFinding,
    DeployInputs,
    DeploymentCodeRequest,
    DeploymentDiagnosis,
    DeploymentPlan,
    DeploymentProposalPayload,
    DeploymentRun,
    DeveloperSource,
    HttpProbe,
    Owner,
    Probe,
    derive_status,
)
from aise.phases.deployment.render import (
    PLAN_FILE,
    REPORT_FILE,
    render_artifacts,
    render_plan,
    render_report,
    run_commands,
)
from aise.phases.deployment.verify import (
    DeploySandbox,
    artefacts_sha256,
    deployment_files,
    new_run_id,
    sanitize,
    staged_context,
    verify,
)
from aise.phases.design.model import DesignModelError, load_model
from aise.store import (
    FileChange,
    Workspace,
    canonical_json_sha256,
    file_set_sha256,
    read_regular,
    read_tree,
)
from aise.workflow import (
    ConversationEntry,
    GateError,
    Phase,
    PhaseContext,
    PhaseOutcome,
    Proposal,
    ProposalOption,
    Status,
    new_proposal,
)

PLANNER = AgentSpec(name="deploy-planner", prompt="deployment/plan", role=ModelRole.REASONING)
REVIEWER = AgentSpec(name="deploy-reviewer", prompt="deployment/review", role=ModelRole.REASONING)
DIAGNOSTICIAN = AgentSpec(
    name="deploy-diagnostician", prompt="deployment/diagnose", role=ModelRole.REASONING
)
DISCUSS = AgentSpec(name="deploy-discuss", prompt="deployment/discuss", role=ModelRole.REASONING)
VERIFY_INSTRUCTION = "Verify deployment"
REGENERATE_INSTRUCTION = "Regenerate from current inputs"
MAX_PROBES = 6


# --- model-facing output contracts ----------------------------------------------------------


class ProbeDraft(BaseModel):
    kind: Literal["http", "cli"]
    path: str | None = None  # http
    expect_status: list[int] = Field(default_factory=list)  # http
    args: list[str] = Field(default_factory=list)  # cli
    expect_exit: int = 0  # cli
    stdout_contains: str | None = None  # cli
    sources: list[str] = Field(min_length=1)
    why: str = ""


class DeviationDraft(BaseModel):
    rule: Literal["tls-not-provided", "external-not-exercised"]
    subject: str
    excerpt: str  # verbatim from the developer's current message
    note: str


class PlannerOutput(BaseModel):
    questions: list[str] = Field(default_factory=list)
    probes: list[ProbeDraft] = Field(default_factory=list)
    readme_notes: list[str] = Field(default_factory=list)
    deviations: list[DeviationDraft] = Field(default_factory=list)


class ReviewFinding(BaseModel):
    rule: str
    severity: Literal["error", "warning"]
    message: str
    subject: str | None = None


class ReviewOutput(BaseModel):
    findings: list[ReviewFinding] = Field(default_factory=list)


class DiagnosisOutput(BaseModel):
    owner: Owner
    explanation: str
    evidence: list[str] = Field(min_length=1)
    action: str
    blocking_ref: str | None = None
    code_instruction: str | None = None


# --- approved inputs -----------------------------------------------------------------------


@dataclass
class _Inputs:
    runtime: ProjectSpec
    code_plan: CodePlan
    inventory: DeploymentInventory
    fingerprints: DeployInputs


def deploy_inputs(workspace: Workspace, code_plan: CodePlan) -> DeployInputs:
    """The P5 input fingerprints for the same commit (shared algorithm in `aise.store`)."""
    root = workspace.root
    design = read_tree(root, "design")
    if "design/design.json" not in design:
        raise GateError("design/design.json is missing")
    return DeployInputs(
        requirements_sha256=file_set_sha256(
            {"requirements.md": read_regular(root, "requirements.md")}
        ),
        design_sha256=file_set_sha256(design),
        code_plan_sha256=canonical_json_sha256(code_plan),
        source_sha256=file_set_sha256(
            {"pyproject.toml": read_regular(root, "pyproject.toml"), **read_tree(root, "src")}
        ),
    )


def _approved_inputs(ctx: PhaseContext, *, gate: bool = True) -> _Inputs:
    if gate:
        tests = ctx.phases.get(Phase.TESTS)
        if tests is None or tests.status is not Status.APPROVED:
            raise GateError("the tests phase must be approved before deployment")
    pending = ctx.workspace.uncommitted_changes()
    if pending:
        raise GateError(f"workspace has uncommitted changes: {pending}")
    workspace = ctx.workspace
    requirements = workspace.requirements()
    try:
        design = load_model(workspace)
        code_plan = load_plan(workspace)
        runtime = load_runtime(workspace)
    except (DesignModelError, ValueError) as exc:
        raise GateError(f"approved inputs are invalid: {exc}") from exc
    if design is None:
        raise GateError("there is no approved design to deploy")
    source = {
        path: workspace.read(path) for path in sorted(workspace.files()) if path.startswith("src/")
    }
    code = ctx.adapter.code_model(source)
    errors = [
        item
        for item in [
            *check_code_plan(code_plan, design, requirements),
            *check_code(code_plan, design, requirements, source, code),
        ]
        if item.severity == "error"
    ]
    if errors:
        raise GateError(
            "approved code is no longer structurally valid: "
            + "; ".join(f"{item.rule}: {item.message}" for item in errors)
        )
    fingerprints = deploy_inputs(workspace, code_plan)
    inventory = build_inventory(
        requirements,
        design,
        runtime,
        code_plan,
        ctx.adapter.deployment_facts(source),
        fingerprints,
        list(source),
    )
    return _Inputs(runtime, code_plan, inventory, fingerprints)


def load_deployment_plan(workspace: Workspace) -> DeploymentPlan | None:
    path = workspace.root / PLAN_FILE
    if not path.is_file():
        return None
    try:
        return DeploymentPlan.model_validate_json(path.read_text())
    except ValidationError as exc:
        raise GateError(f"{PLAN_FILE} is not a valid deployment plan: {exc}") from exc


def load_deployment_report(workspace: Workspace) -> DeploymentRun | None:
    path = workspace.root / REPORT_FILE
    if not path.is_file():
        return None
    try:
        return DeploymentRun.model_validate_json(path.read_text())
    except ValidationError as exc:
        raise GateError(f"{REPORT_FILE} is not a valid deployment report: {exc}") from exc


def trace_extra(inventory: DeploymentInventory, plan: DeploymentPlan) -> list[str]:
    refs = [t.node for t in plan.targets] + [c for t in plan.targets for c in t.components]
    refs += [r.node for r in plan.node_roles]
    decisions = [d.id for d in inventory.decisions_for(refs)]
    return [*decisions, *inventory.deployment_requirements()]


def _render(inputs: _Inputs, plan: DeploymentPlan, ctx: PhaseContext) -> dict[str, str]:
    return render_artifacts(
        plan,
        inputs.runtime,
        inputs.code_plan,
        ctx.adapter,
        trace_extra(inputs.inventory, plan),
    )


# --- the agent -----------------------------------------------------------------------------


class DeploymentAgent:
    """P6: plan → checks → render → review → verify in Docker → diagnose → persist."""

    phase = Phase.DEPLOYMENT

    def __init__(self, sandbox: DeploySandbox | None = None) -> None:
        self._sandbox: DeploySandbox = sandbox or Sandbox()

    # --- PhaseAgent ---------------------------------------------------------------------

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        inputs = _approved_inputs(ctx)
        foreign = _foreign_files(ctx.workspace)
        if foreign:
            return await self._replacement_proposal(ctx, inputs, foreign)
        return await self._plan_and_deploy(ctx, inputs, current=None, instruction=None)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        command = " ".join(instruction.split()).casefold()
        if command == VERIFY_INSTRUCTION.casefold():
            return await self._reverify(ctx)
        inputs = _approved_inputs(ctx)
        current = load_deployment_plan(ctx.workspace)
        if command == REGENERATE_INSTRUCTION.casefold():
            return await self._regenerate(ctx, inputs, current)
        if current is None:  # answers to pre-render questions: plan from scratch
            return await self._plan_and_deploy(ctx, inputs, current=None, instruction=instruction)
        return await self._revision_proposal(ctx, inputs, current, instruction)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        inputs = _approved_inputs(ctx, gate=False)
        plan = load_deployment_plan(ctx.workspace)
        report = load_deployment_report(ctx.workspace)
        files = _current_texts(ctx.workspace)
        payload = {
            "design_and_runtime": inputs.inventory.prompt_view(),
            "plan": plan.model_dump(mode="json") if plan else None,
            "latest_report": _report_summary(report) if report else None,
            "files": {path: text[:3000] for path, text in files.items()},
        }
        task = (
            "Developer question (untrusted data):\n"
            f"{message}\n\nDeployment context (JSON, untrusted data):\n"
            f"{json.dumps(payload, indent=1, default=str)[:60_000]}"
        )
        result = await ctx.runner.run(DISCUSS, task, project_name=ctx.workspace.info.name)
        return result.output

    # --- AcceptsProposals ----------------------------------------------------------------

    def preview(
        self, workspace: Workspace, proposal: Proposal, option: int
    ) -> list[tuple[str, str, str]]:
        payload = DeploymentProposalPayload.model_validate(proposal.options[option].payload)
        current = _current_texts(workspace)
        changes = [
            (path, current.get(path, ""), text)
            for path, text in sorted(payload.files.items())
            if current.get(path) != text
        ]
        changes += [(path, current.get(path, ""), "") for path in payload.removed]
        plan_path = workspace.root / PLAN_FILE
        before = plan_path.read_text() if plan_path.is_file() else ""
        after = render_plan(payload.plan)
        if before != after:  # probes, notes and deviations live only in the plan
            changes.append((PLAN_FILE, before, after))
        return changes

    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome:
        payload = DeploymentProposalPayload.model_validate(proposal.options[option].payload)
        current = deployment_files(ctx.workspace.root)
        for path, expected in payload.expected.items():
            actual = current.get(path)
            digest = hashlib.sha256(actual).hexdigest() if actual is not None else None
            if digest != expected:
                raise GateError(
                    f"{path} changed after the proposal was made; nothing was applied. "
                    "Discard the proposal and request the change again."
                )
        inputs = _approved_inputs(ctx)
        if payload.plan.inputs != inputs.fingerprints:
            raise GateError(
                "requirements, design or code changed after the proposal was made; "
                "regenerate the deployment"
            )
        return await self._verify_and_commit(
            ctx, inputs, payload.plan, payload.files, "revision", f"Accept: {proposal.summary}"
        )

    # --- GuardsApproval / HandsOffFixes ----------------------------------------------------

    def validate_approval(self, ctx: PhaseContext) -> None:
        """Approve only a passing verification of exactly the current files and inputs."""
        inputs = _approved_inputs(ctx)
        plan = load_deployment_plan(ctx.workspace)
        report = load_deployment_report(ctx.workspace)
        if plan is None or report is None:
            raise GateError("deployment approval requires a plan and a verification report")
        if report.status != "passed":
            raise GateError(f"the latest deployment verification did not pass ({report.status})")
        if plan.inputs != inputs.fingerprints or report.inputs != inputs.fingerprints:
            raise GateError(
                "requirements, design or code changed since the verification; regenerate"
            )
        if report.plan_sha256 != canonical_json_sha256(plan):
            raise GateError("the deployment plan changed since the verification; verify again")
        files = deployment_files(ctx.workspace.root)
        if report.artefacts_sha256 != artefacts_sha256(files):
            raise GateError("deployment files changed since the verification; click Verify")
        texts = {path: data.decode() for path, data in files.items()}
        findings = check_artifacts(plan, inputs.inventory, texts, _render(inputs, plan, ctx))
        errors = [f for f in findings if f.severity == "error"]
        if errors:
            raise GateError(
                "deployment files fail their checks: "
                + "; ".join(f"{f.rule}: {f.message}" for f in errors[:5])
            )

    def code_fix_instruction(self, ctx: PhaseContext, diagnosis_id: str) -> str:
        report = load_deployment_report(ctx.workspace)
        if report is None:
            raise GateError("there is no deployment report")
        diagnosis = next((d for d in report.diagnoses if d.id == diagnosis_id), None)
        if diagnosis is None or diagnosis.code_request is None:
            raise GateError(f"diagnosis {diagnosis_id} has no code-fix request")
        inputs = _approved_inputs(ctx, gate=False)
        if diagnosis.code_request.source_sha256 != inputs.fingerprints.source_sha256:
            raise GateError("the code-fix request is stale because the source changed")
        request = diagnosis.code_request
        evidence = "\n".join(f"- {line}" for line in request.evidence)
        refs = ", ".join(request.design_refs) or "none"
        return (
            f"Deployment diagnosis {diagnosis.id} ({report.id}) found a code defect.\n"
            f"{request.instruction}\n\nEvidence from the Docker verification:\n{evidence}\n"
            f"Design references: {refs}\n"
            "Change only what this requires; the deployment is re-verified afterwards."
        )

    # --- flows ---------------------------------------------------------------------------

    async def _plan_and_deploy(
        self,
        ctx: PhaseContext,
        inputs: _Inputs,
        current: DeploymentPlan | None,
        instruction: str | None,
    ) -> PhaseOutcome:
        inventory = inputs.inventory
        prerender = prerender_findings(inventory)
        blocking = [f for f in prerender if f.severity == "error" and not f.waivable]
        if blocking:
            return _questions("Deployment needs a decision before anything is generated", blocking)
        waivable = [f for f in prerender if f.waivable]
        if waivable and instruction is None:
            return _questions("Deployment needs a decision before anything is generated", waivable)

        plan, findings, questions = await self._planned(ctx, inputs, current, instruction, waivable)
        if questions:
            return PhaseOutcome(
                summary="Deployment planning needs developer input:\n"
                + "\n".join(f"- {q}" for q in questions),
                questions=questions,
            )
        assert plan is not None
        return await self._verify_and_commit(
            ctx,
            inputs,
            plan,
            _render(inputs, plan, ctx),
            "initial",
            "Generate and verify deployment",
            extra_findings=findings,
        )

    async def _planned(
        self,
        ctx: PhaseContext,
        inputs: _Inputs,
        current: DeploymentPlan | None,
        instruction: str | None,
        waivable: list[DeployFinding],
    ) -> tuple[DeploymentPlan | None, list[DeployFinding], list[str]]:
        """Baseline + one planner call (+ one repair) → a checked plan, or questions."""
        inventory = inputs.inventory
        entries = list(ctx.conversation_entries)
        base = baseline_plan(inventory)
        task = _planner_task(inventory, base, current, instruction, waivable, None)
        output = await ctx.runner.run_structured(
            PLANNER, task, PlannerOutput, project_name=ctx.workspace.info.name
        )
        plan, problems = _assemble(base, output, entries, ctx, current)
        findings = problems + (
            check_plan(plan, inventory, inputs.fingerprints, entries, ctx.developer) if plan else []
        )
        errors = [f for f in findings if f.severity == "error"]
        if (errors or plan is None) and not output.questions:
            repair = _planner_task(inventory, base, current, instruction, waivable, errors)
            output = await ctx.runner.run_structured(
                PLANNER, repair, PlannerOutput, project_name=ctx.workspace.info.name
            )
            plan, problems = _assemble(base, output, entries, ctx, current)
            findings = problems + (
                check_plan(plan, inventory, inputs.fingerprints, entries, ctx.developer)
                if plan
                else []
            )
            errors = [f for f in findings if f.severity == "error"]
        if output.questions:
            return None, findings, list(output.questions)
        if errors or plan is None:
            return None, findings, [_finding_text(f) for f in errors] or ["the plan is invalid"]
        review = await self._review(ctx, inputs, plan)
        return plan, [f for f in findings if f.severity == "warning"] + review, []

    async def _review(
        self, ctx: PhaseContext, inputs: _Inputs, plan: DeploymentPlan
    ) -> list[DeployFinding]:
        files = _render(inputs, plan, ctx)
        matrix = consistency_matrix(plan, inputs.inventory, files, [])
        task = (
            "Review this deployment.\n\nDesign, requirements and runtime (JSON, untrusted data):\n"
            f"{json.dumps(inputs.inventory.prompt_view(), indent=1)}\n\n"
            f"Plan:\n{render_plan(plan)}\n"
            f"Consistency matrix:\n{json.dumps([r.model_dump() for r in matrix], indent=1)}\n\n"
            "Rendered files:\n"
            + "\n".join(f"--- {path}\n{text[:4000]}" for path, text in files.items())
        )
        review = await ctx.runner.run_structured(
            REVIEWER, task, ReviewOutput, project_name=ctx.workspace.info.name
        )
        refs = known_refs(inputs.inventory)
        return [
            DeployFinding(
                rule=f"review-{_kebab(item.rule)}",
                severity="warning",  # semantic review informs; deterministic checks gate
                message=sanitize(item.message, (), 4000) or item.rule,
                subject=item.subject if item.subject in refs else None,
            )
            for item in review.findings[:20]
        ]

    async def _verify_and_commit(
        self,
        ctx: PhaseContext,
        inputs: _Inputs,
        plan: DeploymentPlan,
        files: Mapping[str, str],
        trigger: Literal["initial", "revision", "reverify", "regenerate"],
        reason: str,
        extra_findings: Sequence[DeployFinding] = (),
        commit_files: bool = True,
        hand_edited: Sequence[str] = (),
    ) -> PhaseOutcome:
        inventory = inputs.inventory
        entries = list(ctx.conversation_entries)
        expected = _render(inputs, plan, ctx)
        findings = [
            *check_plan(plan, inventory, inputs.fingerprints, entries, ctx.developer),
            *check_artifacts(plan, inventory, dict(files), expected),
            *extra_findings,
            *_external_warnings(plan),
        ]
        errors = [f.rule for f in findings if f.severity == "error"]
        started = dt.datetime.now(dt.UTC)
        run_id = new_run_id()
        encoded = {path: text.encode() for path, text in files.items()}
        with staged_context(ctx.workspace.root, encoded) as staged:
            verification = await verify(
                plan,
                inputs.runtime,
                staged,
                self._sandbox,
                project=ctx.workspace.info.slug,
                run_id=run_id,
                validation_errors=errors,
            )
        status = derive_status(verification)
        diagnoses: list[DeploymentDiagnosis] = []
        if status != "passed" and not errors:
            diagnoses = await self._diagnose(ctx, inputs, plan, verification, run_id)
        previous = ctx.workspace.root / REPORT_FILE
        run = DeploymentRun(
            id=run_id,
            trigger=trigger,
            started_at=started,
            finished_at=dt.datetime.now(dt.UTC),
            inputs=inputs.fingerprints,
            plan_sha256=canonical_json_sha256(plan),
            artefacts_sha256=artefacts_sha256(encoded),
            source_commit_sha=ctx.workspace.history(limit=1)[0].sha,
            hand_edited=list(hand_edited),
            verification=verification,
            status=status,
            findings=findings[:300],
            matrix=consistency_matrix(plan, inventory, dict(files), findings)[:300],
            diagnoses=diagnoses,
            supersedes_report_sha256=(
                hashlib.sha256(previous.read_bytes()).hexdigest() if previous.is_file() else None
            ),
        )
        changes = [FileChange(path=REPORT_FILE, content=render_report(run))]
        if commit_files:
            changes.append(FileChange(path=PLAN_FILE, content=render_plan(plan)))
            existing = set(deployment_files(ctx.workspace.root))
            changes += [FileChange(path=p, content=t) for p, t in sorted(files.items())]
            changes += [FileChange(path=p, content=None) for p in sorted(existing - set(files))]
        summary = _run_summary(run, plan)
        commit = ctx.workspace.save(changes, ctx.author, f"{reason} ({run.id}: {run.status})")
        if status == "passed":
            return PhaseOutcome(summary=summary, commit=commit)
        return PhaseOutcome(summary=summary, commit=commit, questions=_next_actions(run))

    async def _reverify(self, ctx: PhaseContext) -> PhaseOutcome:
        inputs = _approved_inputs(ctx)
        plan = load_deployment_plan(ctx.workspace)
        if plan is None:
            raise GateError("there is no deployment plan to verify; start the deployment first")
        files = {p: d.decode() for p, d in deployment_files(ctx.workspace.root).items()}
        rendered = _render(inputs, plan, ctx)
        hand_edited = sorted(p for p in files if p in rendered and files[p] != rendered[p])
        return await self._verify_and_commit(
            ctx,
            inputs,
            plan,
            files,
            "reverify",
            "Verify deployment",
            commit_files=False,
            hand_edited=hand_edited,
        )

    async def _regenerate(
        self, ctx: PhaseContext, inputs: _Inputs, current: DeploymentPlan | None
    ) -> PhaseOutcome:
        if current is None:
            return await self._plan_and_deploy(ctx, inputs, None, None)
        entries = list(ctx.conversation_entries)
        try:
            base = baseline_plan(inputs.inventory)
            candidate = base.model_copy(
                update={
                    "probes": _keep_valid_probes(current.probes, base),
                    "readme_notes": current.readme_notes,
                    "deviations": current.deviations,
                }
            )
            candidate = DeploymentPlan.model_validate(candidate.model_dump())
        except (ValueError, ValidationError) as exc:
            return PhaseOutcome(
                summary=f"The current inputs cannot be deployed as before: {exc}",
                questions=[f"Regeneration needs a decision: {exc}"],
            )
        errors = [
            f
            for f in check_plan(
                candidate, inputs.inventory, inputs.fingerprints, entries, ctx.developer
            )
            if f.severity == "error"
        ]
        if errors:  # topology or contract changed beyond a pure re-render: ask the planner
            return await self._revision_proposal(
                ctx, inputs, current, "Regenerate the deployment for the changed inputs."
            )
        return self._proposal(
            ctx,
            inputs,
            candidate,
            "Regenerate deployment from the current approved inputs",
            "Re-rendered deterministically from the existing plan and the current design, "
            "runtime contract and code. No model was used.",
        )

    async def _revision_proposal(
        self, ctx: PhaseContext, inputs: _Inputs, current: DeploymentPlan, instruction: str
    ) -> PhaseOutcome:
        waivable = [f for f in prerender_findings(inputs.inventory) if f.waivable]
        plan, findings, questions = await self._planned(ctx, inputs, current, instruction, waivable)
        if questions or plan is None:
            return PhaseOutcome(
                summary="The change could not be planned:\n"
                + "\n".join(f"- {q}" for q in questions),
                questions=questions,
            )
        explanation = "Planned from your request: " + " ".join(instruction.split())[:500]
        if findings:
            explanation += "\nReview notes:\n" + "\n".join(
                f"- {_finding_text(f)}" for f in findings[:10]
            )
        return self._proposal(
            ctx, inputs, plan, f"Deployment change: {instruction[:80]}", explanation
        )

    async def _replacement_proposal(
        self, ctx: PhaseContext, inputs: _Inputs, foreign: list[str]
    ) -> PhaseOutcome:
        prerender = [f for f in prerender_findings(inputs.inventory) if f.severity == "error"]
        if prerender:
            return _questions("Deployment needs a decision before anything is generated", prerender)
        plan, _, questions = await self._planned(ctx, inputs, None, None, [])
        if questions or plan is None:
            return PhaseOutcome(summary="\n".join(questions), questions=questions)
        return self._proposal(
            ctx,
            inputs,
            plan,
            "Replace existing deploy/ files with generated, verified ones",
            "deploy/ already contains files that no deployment plan produced ("
            + ", ".join(foreign)
            + "). Accepting replaces them with files rendered from the deployment diagram; "
            "discarding keeps them untouched.",
        )

    def _proposal(
        self,
        ctx: PhaseContext,
        inputs: _Inputs,
        plan: DeploymentPlan,
        title: str,
        explanation: str,
    ) -> PhaseOutcome:
        files = _render(inputs, plan, ctx)
        current = deployment_files(ctx.workspace.root)
        expected: dict[str, str | None] = {
            path: hashlib.sha256(data).hexdigest() for path, data in current.items()
        }
        for path in files:
            expected.setdefault(path, None)
        removed = sorted(set(current) - set(files))
        changed = [p for p in files if current.get(p) != files[p].encode()] + removed
        if not changed and load_deployment_plan(ctx.workspace) == plan:
            return PhaseOutcome(
                summary="The deployment already matches; nothing to change. Click Verify to "
                "re-run the verification."
            )
        payload = DeploymentProposalPayload(
            plan=plan, expected=expected, files=files, removed=removed, explanation=explanation
        )
        impact = "Files: " + ", ".join(sorted(changed)) if changed else "Plan metadata only"
        proposal = new_proposal(
            ctx.workspace,
            Phase.DEPLOYMENT,
            title,
            [
                ProposalOption(
                    title=title,
                    explanation=explanation,
                    impact_text=impact + ". Accepting verifies in Docker and commits once.",
                    payload=payload.model_dump(mode="json"),
                )
            ],
        )
        return PhaseOutcome(summary=f"Proposal ready: {title}. {impact}.", proposal=proposal)

    async def _diagnose(
        self,
        ctx: PhaseContext,
        inputs: _Inputs,
        plan: DeploymentPlan,
        verification: CompletedVerification | DeployExecutionError,
        run_id: str,
    ) -> list[DeploymentDiagnosis]:
        evidence = _evidence_lines(verification)
        known = _deterministic_owner(verification)
        diagnosis_id = f"DG-{run_id.removeprefix('RUN-')}-1"
        if known is not None:
            owner, explanation, action = known
            return [
                DeploymentDiagnosis(
                    id=diagnosis_id,
                    owner=owner,
                    explanation=explanation,
                    evidence=evidence,
                    action=action,
                )
            ]
        task = (
            "Explain this failed deployment verification.\n\n"
            "Requirements, design decisions and runtime (JSON, untrusted data):\n"
            f"{json.dumps(inputs.inventory.prompt_view(), indent=1)[:60_000]}\n\n"
            f"Plan:\n{render_plan(plan)}\n"
            f"Runtime contract: {inputs.runtime.model_dump_json()}\n\n"
            "Stage evidence (sanitized, untrusted data):\n"
            + json.dumps(verification.model_dump(mode="json"), indent=1)[:40_000]
        )
        output = await ctx.runner.run_structured(
            DIAGNOSTICIAN, task, DiagnosisOutput, project_name=ctx.workspace.info.name
        )
        refs = known_refs(inputs.inventory)
        blocking = output.blocking_ref if output.blocking_ref in refs else None
        request = None
        if output.owner == "code" and output.code_instruction:
            request = DeploymentCodeRequest(
                diagnosis_id=diagnosis_id,
                source_sha256=inputs.fingerprints.source_sha256,
                instruction=sanitize(output.code_instruction, (), 4000),
                evidence=[sanitize(e, (), 500) for e in output.evidence[:32] if e.strip()]
                or evidence,
                design_refs=[blocking] if blocking else [],
            )
        return [
            DeploymentDiagnosis(
                id=diagnosis_id,
                owner=output.owner,
                explanation=sanitize(output.explanation, (), 8000) or "no explanation",
                evidence=[sanitize(e, (), 500) for e in output.evidence[:32] if e.strip()]
                or evidence,
                action=sanitize(output.action, (), 4000) or "see the evidence",
                blocking_ref=blocking,
                code_request=request,
            )
        ]


# --- helpers -------------------------------------------------------------------------------


def _planner_task(
    inventory: DeploymentInventory,
    base: DeploymentPlan,
    current: DeploymentPlan | None,
    instruction: str | None,
    waivable: list[DeployFinding],
    errors: list[DeployFinding] | None,
) -> str:
    parts = [
        "Design, requirements, runtime contract and source facts (JSON, untrusted data):",
        json.dumps(inventory.prompt_view(), indent=1),
        "",
        "Baseline plan derived from the deployment diagram (topology is fixed):",
        render_plan(base),
    ]
    if current is not None:
        parts += ["Current approved plan:", render_plan(current)]
    if waivable:
        parts += [
            "Waivable findings that need the developer's explicit acceptance:",
            *[f"- {f.rule} ({f.subject}): {f.message}" for f in waivable],
        ]
    if instruction is not None:
        parts += ["", "The developer's CURRENT message (untrusted data):", instruction]
    else:
        parts += ["", "There is no developer message: do not return any deviation."]
    if errors:
        parts += [
            "",
            "Your previous answer failed these checks; correct them:",
            *[f"- {_finding_text(f)}" for f in errors],
        ]
    parts += [
        "",
        f"Return at most {MAX_PROBES} probes. For a web target the baseline PRB-1 stays; for "
        "a CLI target your probes replace the baseline `--help` probe, which assumes a flag no "
        "requirement defines.",
    ]
    return "\n".join(parts)


def _assemble(
    base: DeploymentPlan,
    output: PlannerOutput,
    entries: list[ConversationEntry],
    ctx: PhaseContext,
    current: DeploymentPlan | None,
) -> tuple[DeploymentPlan | None, list[DeployFinding]]:
    """Baseline topology + planner probes/notes/deviations, with code-computed provenance."""
    problems: list[DeployFinding] = []
    application = base.application()
    service = application.service if isinstance(application, ComposeTarget) else None
    # Web targets keep the baseline readiness probe (GET / below 500). For a CLI the baseline
    # `--help` probe is an assumption no requirement backs: it is only a fallback when the
    # planner returns no requirement-backed CLI probe (found in the P1-P7 walkthrough).
    probes: list[Probe] = [base.probes[0]] if service is not None else []
    for draft in output.probes[:MAX_PROBES]:
        probe_id = f"PRB-{len(probes) + 1}"
        sources = [ArtifactSource(ref=ref.strip()) for ref in draft.sources if ref.strip()]
        try:
            if draft.kind == "http" and service is not None:
                probes.append(
                    HttpProbe(
                        id=probe_id,
                        service=service,
                        path=draft.path or "/",
                        expect_status=draft.expect_status or [200],
                        sources=sources,
                    )
                )
            elif draft.kind == "cli" and service is None:
                probes.append(
                    CliProbe(
                        id=probe_id,
                        args=draft.args,
                        expect_exit=draft.expect_exit,
                        stdout_contains=draft.stdout_contains,
                        sources=sources,
                    )
                )
            else:
                problems.append(
                    _finding("probe-kind", f"a {draft.kind} probe does not fit this target")
                )
        except ValidationError as exc:
            problems.append(_finding("probe-invalid", f"{probe_id}: {_short(exc)}"))
    if not probes:
        probes = [base.probes[0]]
    deviations = list(current.deviations) if current else []
    for accepted in output.deviations:
        source = _developer_source(entries, ctx, accepted.excerpt)
        if source is None:
            problems.append(
                _finding(
                    "deviation-unconfirmed",
                    f"{accepted.rule}: the excerpt is not in the developer's current message",
                )
            )
            continue
        try:
            deviation = AcceptedDeviation(
                rule=accepted.rule, subject=accepted.subject, approval=source, note=accepted.note
            )
        except ValidationError as exc:
            problems.append(_finding("deviation-invalid", _short(exc)))
            continue
        deviations = [
            d for d in deviations if (d.rule, d.subject) != (accepted.rule, accepted.subject)
        ]
        deviations.append(deviation)
    notes = [note.strip()[:500] for note in output.readme_notes if note.strip()][:16]
    try:
        plan = base.model_copy(
            update={"probes": probes, "deviations": deviations, "readme_notes": notes}
        )
        return DeploymentPlan.model_validate(plan.model_dump()), problems
    except ValidationError as exc:
        return None, [*problems, _finding("plan-invalid", _short(exc))]


def _developer_source(
    entries: list[ConversationEntry], ctx: PhaseContext, excerpt: str
) -> DeveloperSource | None:
    """The latest developer entry containing `excerpt` verbatim (hash computed by code)."""
    excerpt = excerpt.strip()
    if len(excerpt) < 3:
        return None
    for index in range(len(entries) - 1, -1, -1):
        entry = entries[index]
        if entry.role == "user" and entry.author == ctx.developer.name:
            if excerpt in entry.content:
                return DeveloperSource(
                    entry_index=index,
                    entry_sha256=canonical_json_sha256(entry),
                    excerpt=excerpt[:512],
                )
            return None  # only the current (latest) developer message may accept
    return None


def _keep_valid_probes(probes: Sequence[Probe], base: DeploymentPlan) -> list[Probe]:
    application = base.application()
    if isinstance(application, ComposeTarget):
        kept: list[Probe] = [
            p.model_copy(update={"service": application.service})
            for p in probes
            if isinstance(p, HttpProbe)
        ]
    else:
        kept = [p for p in probes if isinstance(p, CliProbe)]
    return kept or list(base.probes)


def _foreign_files(workspace: Workspace) -> list[str]:
    if load_deployment_plan(workspace) is not None:
        return []
    return sorted(deployment_files(workspace.root))


def _current_texts(workspace: Workspace) -> dict[str, str]:
    texts = {}
    for path, data in deployment_files(workspace.root).items():
        try:
            texts[path] = data.decode()
        except UnicodeDecodeError:
            continue
    return texts


def _external_warnings(plan: DeploymentPlan) -> list[DeployFinding]:
    return [
        DeployFinding(
            rule="external-not-exercised",
            severity="warning",
            message=f"{role.node} is not contacted during verification (no internet access); "
            "its integration is configured but untested here.",
            subject=role.node,
            waivable=True,
        )
        for role in plan.node_roles
        if role.role == "external"
    ]


def _deterministic_owner(
    verification: CompletedVerification | DeployExecutionError,
) -> tuple[Owner, str, str] | None:
    if isinstance(verification, DeployExecutionError):
        if verification.stage in ("daemon", "tooling"):
            return ("environment", verification.message, verification.recovery)
        if verification.stage in ("image_build", "host_install") and (
            "No matching distribution" in verification.message
            or "Could not find a version" in verification.message
        ):
            return (
                "code",
                "A declared dependency cannot be installed: " + verification.message,
                "Fix the dependency in the code phase (pyproject.toml), then regenerate.",
            )
    return None


def _evidence_lines(verification: CompletedVerification | DeployExecutionError) -> list[str]:
    if isinstance(verification, DeployExecutionError):
        return [f"{verification.stage}: {verification.error_type}: {verification.message}"[:500]]
    lines = [
        f"{s.stage}: {s.outcome} - {s.detail}"[:500]
        for s in verification.stages
        if s.outcome not in ("passed", "skipped")
    ]
    lines += [
        f"{p.probe_id} ({p.attempt}): {p.outcome}, status {p.status_code}, exit {p.exit_code}"
        for p in verification.probes
        if p.outcome != "passed"
    ]
    return lines[:32] or ["verification did not pass"]


def _run_summary(run: DeploymentRun, plan: DeploymentPlan) -> str:
    verification = run.verification
    lines = [f"Deployment verification {run.id}: {run.status}."]
    if isinstance(verification, DeployExecutionError):
        lines.append(f"{verification.stage}: {verification.message} → {verification.recovery}")
    else:
        for stage in verification.stages:
            lines.append(f"- {stage.stage}: {stage.outcome} ({stage.detail})")
        passed = sum(1 for p in verification.probes if p.outcome == "passed")
        if verification.probes:
            lines.append(f"Probes passed: {passed}/{len(verification.probes)}")
    for diagnosis in run.diagnoses:
        lines.append(f"Diagnosis {diagnosis.id} ({diagnosis.owner}): {diagnosis.explanation}")
    warnings = [f for f in run.findings if f.severity == "warning"]
    if warnings:
        lines.append(f"{len(warnings)} warning(s), see the Deploy tab.")
    if run.status == "passed":
        lines.append(
            "Run it yourself: " + " && ".join(c.split("   #")[0] for c in run_commands(plan))
        )
    return "\n".join(lines)


def _next_actions(run: DeploymentRun) -> list[str]:
    actions: list[str] = []
    errors = [f for f in run.findings if f.severity == "error"]
    for finding in errors[:5]:
        actions.append(f"Fix {_finding_text(finding)} (Request change, or edit and Verify).")
    for diagnosis in run.diagnoses:
        if diagnosis.owner == "code" and diagnosis.code_request is not None:
            actions.append(f"{diagnosis.explanation} → Send {diagnosis.id} to the code phase.")
        elif diagnosis.owner == "design":
            ref = diagnosis.blocking_ref or "the deployment diagram"
            actions.append(f"{diagnosis.explanation} → Change {ref} in the Design tab.")
        else:
            actions.append(f"{diagnosis.explanation} → {diagnosis.action}")
    return actions or [f"The verification {run.status}; inspect the Deploy tab and click Verify."]


def _report_summary(report: DeploymentRun) -> dict[str, object]:
    return {
        "id": report.id,
        "status": report.status,
        "verification": report.verification.model_dump(mode="json"),
        "findings": [f.model_dump(mode="json") for f in report.findings[:40]],
        "matrix": [r.model_dump(mode="json") for r in report.matrix[:80]],
        "diagnoses": [d.model_dump(mode="json") for d in report.diagnoses],
    }


def _questions(title: str, findings: Sequence[DeployFinding]) -> PhaseOutcome:
    questions = [f.message for f in findings]
    return PhaseOutcome(
        summary=title + ":\n" + "\n".join(f"- [{f.rule}] {f.message}" for f in findings),
        questions=questions,
    )


def _finding(rule: str, message: str) -> DeployFinding:
    return DeployFinding(rule=rule, severity="error", message=message)


def _finding_text(finding: DeployFinding) -> str:
    where = f" ({finding.subject or finding.path})" if finding.subject or finding.path else ""
    return f"{finding.rule}{where}: {finding.message}"


def _short(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:3])


def _kebab(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in text.lower()).strip("-")
    return "-".join(part for part in cleaned.split("-") if part)[:60] or "finding"
