"""P4 code agent orchestration: approved design to an in-memory generated project."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aise.core import AgentSpec, ModelRole
from aise.core.errors import StructuredOutputError
from aise.phases.codegen.advisory import blocking
from aise.phases.codegen.checks import check_code_and_types, check_generation_design
from aise.phases.codegen.edits import AppliedCode, EditConflictError, apply_edits
from aise.phases.codegen.models import (
    AddFile,
    CodeContract,
    CodeFinding,
    CodePlan,
    CodeProposalPayload,
    CodeRevision,
    DeleteFile,
    DesignRevisionRequired,
    FileEdit,
    GeneratedFile,
    GenerationUnit,
    PlannedFile,
    ReplaceFile,
    RevisionDecision,
    RevisionOutline,
    RevisionOutlineFile,
)
from aise.phases.codegen.planning import (
    add_implicit_dependencies,
    check_plan,
    code_contract,
    normalize_component_dependencies,
    normalize_design_refs,
    ordered_units,
    unit_levels,
)
from aise.phases.codegen.render import load_plan, render_pyproject, render_readme
from aise.phases.codegen.trace_checks import complete_interaction_traces
from aise.phases.design.agent import decision_log, design_json
from aise.phases.design.checks import check as check_design
from aise.phases.design.model import DESIGN_FILE, DesignModel, DesignModelError, load_model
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
    new_proposal,
)

PLANNER = AgentSpec(name="code-planner", prompt="codegen/plan", role=ModelRole.REASONING)
WRITER = AgentSpec(name="code-writer", prompt="codegen/write", role=ModelRole.CODING)
REVIEWER = AgentSpec(name="code-reviewer", prompt="codegen/review", role=ModelRole.REASONING)
EDITOR = AgentSpec(name="code-editor", prompt="codegen/edit", role=ModelRole.CODING)
DISCUSS = AgentSpec(name="code-discuss", prompt="codegen/discuss", role=ModelRole.REASONING)


class GeneratedUnit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component: str
    files: list[GeneratedFile] = Field(min_length=1)


class CodeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[CodeFinding] = Field(default_factory=list)


class CodeEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edits: list[GeneratedFile] = Field(min_length=1)


@dataclass(frozen=True)
class CodeDraft:
    base_sha: str
    plan: CodePlan
    files: dict[str, str]


@dataclass(frozen=True)
class CodeAssessment:
    deterministic: list[CodeFinding]
    reviews: dict[str, list[CodeFinding]]

    @property
    def findings(self) -> list[CodeFinding]:
        return _merge_findings(
            [*self.deterministic, *(item for items in self.reviews.values() for item in items)]
        )


@dataclass(frozen=True)
class RepairedCode:
    draft: CodeDraft
    assessment: CodeAssessment


class CodeAgent:
    phase = Phase.CODE

    def preview(
        self, workspace: Workspace, proposal: Proposal, option: int
    ) -> list[tuple[str, str, str]]:
        """Return text previews only while a strictly validated proposal still applies."""
        if not 0 <= option < len(proposal.options):
            return []
        try:
            payload = CodeProposalPayload.model_validate(proposal.options[option].payload)
            return _apply_revision_edits(_current_files(workspace), payload.edits).previews
        except (ValidationError, EditConflictError, FileNotFoundError):
            return []

    def validate_approval(self, ctx: PhaseContext) -> None:
        """Re-run the deterministic design alignment checks right before approval.

        Generation checks only prove the code matched the design it was generated from. The
        design may have changed since, so approval rechecks the current source against the
        current approved requirements, design and generation plan without any model call.
        """
        requirements, design = _revision_inputs(ctx)
        try:
            plan = load_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current generation plan is invalid: {exc}") from exc
        files = _current_files(ctx.workspace)
        errors = [
            item
            for item in check_code_and_types(
                plan, design, requirements, files, ctx.adapter.code_model(files)
            )
            if item.severity == "error"
        ]
        if errors:
            details = "; ".join(
                f"{item.rule} ({item.element or item.path}): {item.message}" for item in errors
            )
            raise GateError(
                "code no longer matches the approved design; revise it before approval: " + details
            )

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        base_sha = ctx.workspace.history(limit=1)[0].sha
        requirements, design = _revision_inputs(ctx)
        try:
            current_plan = load_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current generation plan is invalid: {exc}") from exc
        current_files = _current_files(ctx.workspace)
        task = _revision_task(instruction, current_plan, requirements, design, current_files, ctx)
        decision: CodeRevision | DesignRevisionRequired
        try:
            response = await ctx.runner.run_structured(
                EDITOR, task, RevisionDecision, project_name=ctx.workspace.info.name
            )
            decision = response.decision
        except StructuredOutputError as exc:
            if not _cut_off(exc):
                raise
            decision = await self._revision_in_parts(ctx, task, current_files)
        if isinstance(decision, DesignRevisionRequired):
            if decision.blocking_ref not in _approved_references(requirements, design):
                raise GateError(
                    "code editor returned an unknown blocking requirement/design reference: "
                    f"{decision.blocking_ref}"
                )
            return PhaseOutcome(
                summary=(
                    "No code proposal: the approved design must change first at "
                    f"{decision.blocking_ref}. {decision.explanation}"
                )
            )

        assert isinstance(decision, CodeRevision)
        decision.edits = _validate_revision_edits(decision.edits, current_files)
        decision.plan = normalize_component_dependencies(
            normalize_design_refs(decision.plan, design, requirements), design
        )
        if not decision.edits and decision.plan == current_plan:
            return PhaseOutcome(
                summary="No code change proposed: the request changes no source file "
                "(README.md and pyproject.toml are rendered from the plan)."
            )
        plan_problems = blocking(check_plan(decision.plan, design, requirements))
        if plan_problems:
            details = "; ".join(_finding_text(item) for item in plan_problems)
            raise GateError(f"revision returned an invalid code plan: {details}")
        try:
            applied = _apply_revision_edits(current_files, decision.edits)
        except EditConflictError as exc:
            raise GateError(f"revision conflicts with the current code: {exc}") from exc
        decision.plan = add_implicit_dependencies(decision.plan, applied.files)
        candidate_files = dict(applied.files)
        candidate_files["pyproject.toml"] = render_pyproject(decision.plan)
        candidate_files["README.md"] = render_readme(decision.plan, [])
        candidate = CodeDraft(base_sha=base_sha, plan=decision.plan, files=candidate_files)
        assessment = await self._review_with_inputs(ctx, candidate, requirements, design)
        repaired = await self._repair_with_inputs(
            ctx, candidate, assessment, requirements, design, scope=set(applied.changed_paths)
        )
        errors = [item for item in repaired.assessment.findings if item.severity == "error"]
        if errors:
            details = "; ".join(_finding_text(item) for item in errors)
            raise GateError(f"revised code remains invalid after one repair pass: {details}")
        warnings = [item for item in repaired.assessment.findings if item.severity == "warning"]
        final_files = dict(repaired.draft.files)
        final_files["pyproject.toml"] = render_pyproject(decision.plan)
        final_files["README.md"] = render_readme(decision.plan, warnings)
        edits = _edits_between(current_files, final_files)
        if not edits:
            return PhaseOutcome(summary="No code change proposed: the request changes nothing.")
        current_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if current_sha != base_sha or pending:
            raise GateError(
                "workspace changed during code revision; refusing stale proposal "
                f"(base {base_sha}, current {current_sha}, pending {pending})"
            )
        payload = CodeProposalPayload(
            plan=decision.plan,
            edits=edits,
            design_sha256=_design_fingerprint(ctx.workspace),
            impact=decision.impact,
            findings=warnings,
        )
        impact_text = decision.impact
        if warnings:
            impact_text += "\nWarnings:\n" + "\n".join(
                f"- {_finding_text(item)}" for item in warnings
            )
        option = ProposalOption(
            title=instruction.strip()[:80] or "Code revision",
            explanation=decision.explanation,
            impact_text=impact_text,
            payload=payload.model_dump(mode="json"),
        )
        summary = (
            f"Proposed {len(edits)} code file change"
            f"{'s' if len(edits) != 1 else ''} (accept or discard):\n{impact_text}"
        )
        proposal = new_proposal(ctx.workspace, Phase.CODE, summary, [option])
        return PhaseOutcome(summary=summary, proposal=proposal)

    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome:
        """Revalidate a stored option against current design and files, then commit once."""
        if proposal.phase is not Phase.CODE or not 0 <= option < len(proposal.options):
            raise GateError("this is not a valid code proposal option")
        try:
            payload = CodeProposalPayload.model_validate(proposal.options[option].payload)
        except ValidationError as exc:
            raise GateError(f"invalid proposal payload: {exc}") from exc
        requirements, design = _revision_inputs(ctx)
        try:
            load_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current generation plan is invalid: {exc}") from exc
        if payload.design_sha256 != _design_fingerprint(ctx.workspace):
            raise GateError("this code proposal no longer applies because the design changed")
        if any(item.severity == "error" for item in payload.findings):
            raise GateError("invalid proposal payload: stored findings contain an error")
        payload.plan = normalize_component_dependencies(
            normalize_design_refs(payload.plan, design, requirements), design
        )
        plan_problems = blocking(check_plan(payload.plan, design, requirements))
        if plan_problems:
            details = "; ".join(_finding_text(item) for item in plan_problems)
            raise GateError(f"this code proposal has an invalid plan: {details}")

        current_sha = ctx.workspace.history(limit=1)[0].sha
        current_files = _current_files(ctx.workspace)
        try:
            applied = _apply_revision_edits(current_files, payload.edits)
        except EditConflictError as exc:
            raise GateError(f"this code proposal no longer applies: {exc}") from exc
        if not applied.changed_paths:
            raise GateError("this code proposal no longer applies: it changes no file")
        model = ctx.adapter.code_model(applied.files)
        findings = check_code_and_types(payload.plan, design, requirements, applied.files, model)
        errors = [item for item in findings if item.severity == "error"]
        if errors:
            details = "; ".join(_finding_text(item) for item in errors)
            raise GateError(f"revised code is invalid and was not accepted: {details}")
        warnings = _merge_findings(
            [
                *(item for item in payload.findings if item.severity == "warning"),
                *(item for item in findings if item.severity == "warning"),
            ]
        )
        expected_metadata = {
            "pyproject.toml": render_pyproject(payload.plan),
            "README.md": render_readme(payload.plan, warnings),
        }
        mismatched = [
            path
            for path, content in expected_metadata.items()
            if applied.files.get(path) != content
        ]
        if mismatched:
            raise GateError(
                "this code proposal contains stale or non-deterministic metadata: "
                + ", ".join(mismatched)
            )
        pending = ctx.workspace.uncommitted_changes()
        latest_sha = ctx.workspace.history(limit=1)[0].sha
        if latest_sha != current_sha or pending:
            raise GateError(
                "workspace changed while accepting the code proposal; refusing stale save "
                f"(base {current_sha}, current {latest_sha}, pending {pending})"
            )
        changes = [
            FileChange(path=path, content=applied.files.get(path)) for path in applied.changed_paths
        ]
        chosen = proposal.options[option]
        commit = ctx.workspace.save(changes, ctx.author, f"Revise code: {chosen.title[:60]}")
        summary = f"Accepted {len(changes)} code file change{'s' if len(changes) != 1 else ''}."
        if warnings:
            summary += f" {len(warnings)} warning{'s' if len(warnings) != 1 else ''} remain."
        return PhaseOutcome(summary=summary, commit=commit)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        """Explain the approved code and its traces without changing workspace state."""
        requirements, design = _revision_inputs(ctx)
        try:
            plan = load_plan(ctx.workspace)
        except ValueError as exc:
            raise GateError(f"the current generation plan is invalid: {exc}") from exc
        task = _discussion_task(
            message,
            plan,
            requirements,
            design,
            _current_files(ctx.workspace),
            ctx,
        )
        result = await ctx.runner.run(DISCUSS, task, project_name=ctx.workspace.info.name)
        return result.output

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        draft = await self._generate(ctx)
        repaired = await self._repair(ctx, draft, await self._review(ctx, draft))
        # Errors left after the repair no longer discard the whole run (a nine-minute loss in
        # the habit-tracker walkthrough): the code is saved, approval stays blocked by
        # validate_approval, and the developer lets aise fix exactly these in a short revision.
        errors = [item for item in repaired.assessment.findings if item.severity == "error"]
        warnings = [item for item in repaired.assessment.findings if item.severity == "warning"]
        files = dict(repaired.draft.files)
        files["README.md"] = render_readme(repaired.draft.plan, warnings)
        current_sha = ctx.workspace.history(limit=1)[0].sha
        pending = ctx.workspace.uncommitted_changes()
        if current_sha != repaired.draft.base_sha or pending:
            raise GateError(
                "workspace changed during code generation; refusing stale save "
                f"(base {repaired.draft.base_sha}, current {current_sha}, pending {pending})"
            )
        changes = [FileChange(path=path, content=files[path]) for path in sorted(files)]
        commit = ctx.workspace.save(changes, ctx.author, "Draft code")
        summary = f"Generated and reviewed {len(files)} files in one commit."
        if errors:
            label = "problem" if len(errors) == 1 else "problems"
            summary += (
                f"\n{len(errors)} {label} must be fixed before approval (use 'Let aise fix "
                "them'):\n" + "\n".join(f"- {_finding_text(item)}" for item in errors)
            )
        if warnings:
            label = "warning" if len(warnings) == 1 else "warnings"
            summary += f" {len(warnings)} {label} remain:\n" + "\n".join(
                f"- {_finding_text(item)}" for item in warnings
            )
        return PhaseOutcome(summary=summary, commit=commit)

    async def _generate(self, ctx: PhaseContext) -> CodeDraft:
        base_sha = ctx.workspace.history(limit=1)[0].sha
        plan = await self._plan(ctx)
        requirements = ctx.workspace.requirements()
        design = load_model(ctx.workspace)
        if design is None:
            raise GateError("approved design disappeared during code planning")
        files: dict[str, str] = {}
        contracts: dict[str, CodeContract] = {}
        for level in unit_levels(plan):
            # units of one level depend only on earlier levels: generate them concurrently
            generated_units = await ctx.runner.gather(
                ctx.runner.run_structured(
                    WRITER,
                    _writer_task(plan, unit, requirements, design, contracts),
                    GeneratedUnit,
                    project_name=ctx.workspace.info.name,
                )
                for unit in level
            )
            for unit, generated in zip(level, generated_units, strict=True):
                _validate_generated_unit(unit, generated)
                generated_by_path = {item.path: item for item in generated.files}
                for planned_file in unit.files:
                    generated_file = generated_by_path[planned_file.path]
                    files[generated_file.path] = generated_file.content
            model = ctx.adapter.code_model(files)
            for unit in level:
                contracts[unit.component] = code_contract(unit, model)
        plan = add_implicit_dependencies(plan, files)
        files["pyproject.toml"] = render_pyproject(plan)
        files["README.md"] = render_readme(plan, [])
        return CodeDraft(base_sha=base_sha, plan=plan, files=files)

    async def _revision_in_parts(
        self, ctx: PhaseContext, task: str, current_files: dict[str, str]
    ) -> CodeRevision:
        """An outline first, then one call per file, run in parallel (tic-tac-toe walkthrough:
        the single answer of a many-file change was cut off three times at the model's output
        limit). aise binds the current file hashes itself."""
        name = ctx.workspace.info.name
        outline = await ctx.runner.run_structured(
            EDITOR, f"{task}\n\n{_OUTLINE_REQUEST}", RevisionOutline, project_name=name
        )
        writes = [item for item in outline.files if item.op != "delete"]
        written = await ctx.runner.gather(
            ctx.runner.run_structured(
                EDITOR,
                _file_request(task, outline, item, current_files.get(item.path)),
                GeneratedFile,
                project_name=name,
            )
            for item in writes
        )
        edits: list[FileEdit] = []
        for item, generated in zip(writes, written, strict=True):
            if generated.path != item.path:
                raise GateError(f"code editor wrote {generated.path}; expected {item.path}")
            if item.path in current_files:
                edits.append(
                    ReplaceFile(
                        path=item.path,
                        content=generated.content,
                        expected_sha256=_sha256(current_files[item.path]),
                    )
                )
            else:
                edits.append(AddFile(path=item.path, content=generated.content))
        for item in outline.files:
            if item.op == "delete" and item.path in current_files:
                edits.append(
                    DeleteFile(path=item.path, expected_sha256=_sha256(current_files[item.path]))
                )
        return CodeRevision(
            explanation=outline.explanation,
            impact=outline.impact,
            plan=outline.plan,
            edits=edits,
        )

    async def _review(self, ctx: PhaseContext, draft: CodeDraft) -> CodeAssessment:
        requirements, design = _approved_inputs(ctx)
        return await self._review_with_inputs(ctx, draft, requirements, design)

    async def _review_with_inputs(
        self,
        ctx: PhaseContext,
        draft: CodeDraft,
        requirements: RequirementsDoc,
        design: DesignModel,
    ) -> CodeAssessment:
        model = ctx.adapter.code_model(draft.files)
        deterministic = check_code_and_types(draft.plan, design, requirements, draft.files, model)
        reviews: dict[str, list[CodeFinding]] = {}
        units = ordered_units(draft.plan)
        results = await ctx.runner.gather(  # one review per component, independent
            ctx.runner.run_structured(
                REVIEWER,
                _review_task(draft, unit, requirements, design, deterministic),
                CodeReview,
                project_name=ctx.workspace.info.name,
            )
            for unit in units
        )
        for unit, review in zip(units, results, strict=True):
            review = _validate_review(unit, review)
            # An LLM review is advice: it once called correct code wrong and the editor brought
            # back a fixed crash (habit-tracker walkthrough). Only deterministic and type checks
            # order a repair; the reviewer's opinions stay visible as warnings.
            reviews[unit.component] = [_advisory(item) for item in review.findings]
        return CodeAssessment(deterministic=deterministic, reviews=reviews)

    async def _repair(
        self, ctx: PhaseContext, draft: CodeDraft, assessment: CodeAssessment
    ) -> RepairedCode:
        requirements, design = _approved_inputs(ctx)
        return await self._repair_with_inputs(ctx, draft, assessment, requirements, design)

    async def _repair_with_inputs(
        self,
        ctx: PhaseContext,
        draft: CodeDraft,
        assessment: CodeAssessment,
        requirements: RequirementsDoc,
        design: DesignModel,
        scope: set[str] | None = None,
    ) -> RepairedCode:
        """`scope`: in a revision, the files it changed. The repair may also touch a file a
        check reports, but nothing else (habit-tracker walkthrough: a web-server revision
        rewrote the repository and brought back a fixed crash)."""
        errors = _errors_by_component(draft.plan, assessment)
        files = dict(draft.files)
        for unit in ordered_units(draft.plan):
            unit_errors = errors.get(unit.component, [])
            if not unit_errors:
                continue
            task = _edit_task(draft.plan, unit, requirements, design, files, unit_errors)
            response = await ctx.runner.run_structured(
                EDITOR, task, CodeEdits, project_name=ctx.workspace.info.name
            )
            response = _validate_repair(unit, response, files)
            allowed = None if scope is None else scope | {e.path for e in unit_errors if e.path}
            replacements: list[FileEdit] = [
                ReplaceFile(
                    path=edit.path,
                    content=edit.content,
                    expected_sha256=_sha256(files[edit.path]),
                )
                for edit in response.edits
                if allowed is None or edit.path in allowed
            ]
            if not replacements:
                continue  # every edit was outside the revision's scope; the checks decide
            try:
                applied = apply_edits(files, replacements)
            except EditConflictError as exc:
                raise GateError(f"repair for {unit.component} conflicts: {exc}") from exc
            if not applied.changed_paths:
                raise GateError(f"repair for {unit.component} changed no source file")
            files = applied.files

        # mechanical trace ids are added by aise itself, not left to the model
        files = complete_interaction_traces(
            draft.plan, design, requirements, files, ctx.adapter.code_model(files)
        )
        repaired = CodeDraft(base_sha=draft.base_sha, plan=draft.plan, files=files)
        model = ctx.adapter.code_model(files)
        deterministic = check_code_and_types(draft.plan, design, requirements, files, model)
        warnings = {
            component: [item for item in findings if item.severity == "warning"]
            for component, findings in assessment.reviews.items()
        }
        return RepairedCode(
            draft=repaired,
            assessment=CodeAssessment(deterministic=deterministic, reviews=warnings),
        )

    async def _plan(self, ctx: PhaseContext) -> CodePlan:
        requirements, design = _approved_inputs(ctx)
        task = _plan_task(requirements, design)
        plan = await ctx.runner.run_structured(
            PLANNER, task, CodePlan, project_name=ctx.workspace.info.name
        )
        plan = normalize_component_dependencies(
            normalize_design_refs(_complete_package_initialisers(plan), design, requirements),
            design,
        )
        problems = blocking(check_plan(plan, design, requirements))
        if problems:
            feedback = "\n".join(
                f"- {item.rule} ({item.path or item.element or item.design_ref or 'plan'}): "
                f"{item.message}"
                for item in problems
            )
            retry = (
                f"{task}\n\nYour previous plan:\n{plan.model_dump_json(indent=2)}\n\n"
                "Return the complete corrected plan after fixing these findings:\n"
                f"{feedback}"
            )
            plan = await ctx.runner.run_structured(
                PLANNER, retry, CodePlan, project_name=ctx.workspace.info.name
            )
            plan = normalize_component_dependencies(
                normalize_design_refs(_complete_package_initialisers(plan), design, requirements),
                design,
            )
            problems = blocking(check_plan(plan, design, requirements))
        if problems:
            details = "; ".join(f"{item.rule}: {item.message}" for item in problems)
            raise GateError(f"code plan remains invalid after one correction: {details}")
        return plan


def _complete_package_initialisers(plan: CodePlan) -> CodePlan:
    """Add mechanical package markers so model planning cannot omit import infrastructure."""
    completed = plan.model_copy(deep=True)
    existing = {file.path for unit in completed.units for file in unit.files}
    owners: dict[str, int] = {}
    root = PurePosixPath("src") / completed.package
    for index, unit in enumerate(completed.units):
        for file in unit.files:
            path = PurePosixPath(file.path)
            if file.kind != "python" or not path.is_relative_to(root):
                continue
            parent = path.parent
            while parent.is_relative_to(root):
                owners.setdefault((parent / "__init__.py").as_posix(), index)
                if parent == root:
                    break
                parent = parent.parent
    for init_path, owner in sorted(owners.items()):
        if init_path in existing:
            continue
        unit = completed.units[owner]
        unit.files.append(
            PlannedFile(
                path=init_path,
                component=unit.component,
                purpose="Python package initialiser",
                kind="python",
            )
        )
        existing.add(init_path)
    return completed


def _approved_inputs(ctx: PhaseContext) -> tuple[RequirementsDoc, DesignModel]:
    requirements, design = _validated_inputs(ctx)
    existing = [
        path
        for path in ctx.workspace.files(ArtifactKind.CODE)
        if path.startswith("src/") and not _placeholder_source(ctx.workspace.read(path))
    ]
    if existing:
        raise GateError(f"existing source must be adopted or removed before generation: {existing}")
    return requirements, design


def _revision_inputs(ctx: PhaseContext) -> tuple[RequirementsDoc, DesignModel]:
    return _validated_inputs(ctx)


def _validated_inputs(ctx: PhaseContext) -> tuple[RequirementsDoc, DesignModel]:
    requirements = ctx.workspace.requirements()
    try:
        design = load_model(ctx.workspace)
    except DesignModelError as exc:
        raise GateError(f"approved design is invalid: {exc}") from exc
    if design is None:
        raise GateError("there is no approved design to generate")
    design_errors = [
        item for item in check_design(design, requirements) if item.severity == "error"
    ]
    if design_errors:
        details = "; ".join(
            f"{item.rule} ({item.element}): {item.message}" for item in design_errors
        )
        raise GateError(f"approved design is invalid: {details}")
    generation_errors = check_generation_design(design)
    if generation_errors:
        details = "; ".join(
            f"{item.rule} ({item.element}): {item.message}" for item in generation_errors
        )
        raise GateError(f"approved design is not code-generatable: {details}")
    pending = ctx.workspace.uncommitted_changes()
    if pending:
        raise GateError(f"workspace has uncommitted changes: {pending}")
    return requirements, design


def _placeholder_source(text: str) -> bool:
    meaningful = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return not meaningful or meaningful == ["pass"] or meaningful == ["..."]


def _current_files(workspace: Workspace) -> dict[str, str]:
    editable = [
        path
        for path in workspace.files()
        if path.startswith("src/") or path in {"README.md", "pyproject.toml"}
    ]
    return {path: workspace.read(path) for path in editable}


def _validate_revision_edits(edits: list[FileEdit], files: dict[str, str]) -> list[FileEdit]:
    """The edits a revision proposes, made consistent with the current files it was asked about:
    README.md and pyproject.toml are rendered from the plan (model edits to them are dropped),
    an addition of an existing file becomes a replacement, a deletion of a missing file is
    dropped, and hashes are bound by aise (a copied hash used to discard the whole revision).
    The proposal still carries these hashes, so Accept refuses it if the files change later."""
    normalized: list[FileEdit] = []
    for edit in edits:
        if edit.path in {"README.md", "pyproject.toml"}:
            continue
        current = files.get(edit.path)
        if isinstance(edit, DeleteFile):
            if current is not None:
                normalized.append(edit.model_copy(update={"expected_sha256": _sha256(current)}))
            continue
        if current is None:
            normalized.append(AddFile(path=edit.path, content=edit.content))
        else:
            normalized.append(
                ReplaceFile(path=edit.path, content=edit.content, expected_sha256=_sha256(current))
            )
    return normalized


def _apply_revision_edits(files: dict[str, str], edits: list[FileEdit]) -> AppliedCode:
    for edit in edits:
        if isinstance(edit, AddFile) and edit.path in files:
            raise EditConflictError(f"{edit.path} exists but the proposal requires it to be absent")
        if isinstance(edit, DeleteFile) and edit.path not in files:
            raise EditConflictError(
                f"{edit.path} is missing so its expected hash cannot be verified"
            )
    return apply_edits(files, edits)


def _edits_between(before: dict[str, str], after: dict[str, str]) -> list[FileEdit]:
    edits: list[FileEdit] = []
    for path in sorted(set(before) | set(after)):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        if old is None:
            assert new is not None
            edits.append(AddFile(path=path, content=new))
        elif new is None:
            edits.append(DeleteFile(path=path, expected_sha256=_sha256(old)))
        else:
            edits.append(ReplaceFile(path=path, content=new, expected_sha256=_sha256(old)))
    return edits


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _design_fingerprint(workspace: Workspace) -> str:
    return _sha256(workspace.read(DESIGN_FILE))


def _approved_references(requirements: RequirementsDoc, design: DesignModel) -> set[str]:
    return {
        *(item.id for item in requirements.requirements),
        *(item.id for item in design.use_cases),
        *(f"actor:{item.name}" for item in design.actors),
        *(f"class:{item.name}" for item in design.classes),
        *(f"component:{item.name}" for item in design.components),
        *(item.id for item in design.decisions),
    }


_OUTLINE_REQUEST = (
    "Mode: revision outline. Your complete answer would be too long for one reply. "
    "Return only the outline: the explanation, the impact, the complete candidate CodePlan, and "
    "for every file you add, replace or delete its path, the operation and one or two sentences "
    "on what changes in it. Do not include any file content; each file is written in a call of "
    "its own afterwards."
)


def _file_request(
    task: str, outline: RevisionOutline, item: RevisionOutlineFile, current: str | None
) -> str:
    return (
        f"{task}\n\nMode: one file of an outlined revision.\n"
        f"Revision outline:\n{outline.model_dump_json(indent=2)}\n\n"
        f"Write the complete new content of {item.path} ({item.op}): {item.change}\n"
        + (
            "Current content:\n" + current
            if current is not None
            else "The file does not exist yet."
        )
        + "\nReturn only this file's path and its complete content."
    )


def _cut_off(error: StructuredOutputError) -> bool:
    """The model stopped mid-answer (output limit), not a malformed but complete answer."""
    return "EOF while parsing" in error.errors


def _revision_task(
    instruction: str,
    plan: CodePlan,
    requirements: RequirementsDoc,
    design: DesignModel,
    files: dict[str, str],
    ctx: PhaseContext,
) -> str:
    # The code model (an AST dump) and the trace index were left out: both are read off the
    # source below and together made up more than half of a 225 000-character task, which
    # buried the request (habit-tracker walkthrough).
    structure = design.model_copy(update={"decisions": []})
    source = {path: content for path, content in files.items() if path.startswith("src/")}
    return "\n\n".join(
        [
            "Classify and prepare this requested change against the approved inputs.",
            f"Approved requirements:\n{render_requirements(requirements)}",
            f"Approved design:\n{design_json(structure)}",
            f"Approved decision log:\n{decision_log(design.decisions)}",
            f"Current validated code plan:\n{plan.model_dump_json()}",
            "Current source files (their @trace comments are the trace links):\n"
            + json.dumps(source, indent=2),
            "Current file SHA-256 (copy the exact value into expected_sha256 of every replace or "
            "delete edit):\n"
            + json.dumps(
                {path: _sha256(content) for path, content in sorted(files.items())}, indent=2
            ),
            f"Change requested by the developer:\n{instruction}",
        ]
    )


def _discussion_task(
    message: str,
    plan: CodePlan,
    requirements: RequirementsDoc,
    design: DesignModel,
    files: dict[str, str],
    ctx: PhaseContext,
) -> str:
    source = {path: content for path, content in files.items() if path.startswith("src/")}
    model = ctx.adapter.code_model(source)
    traces = ctx.workspace.trace_index()
    terms = {
        match.group(0).casefold()
        for match in re.finditer(r"[A-Za-z_][A-Za-z0-9_.:/-]*", message)
        if len(match.group(0)) >= 3
    }
    matched_refs = [
        ref for ref in traces.refs if _matches_terms([ref.path, ref.element or "", *ref.ids], terms)
    ]
    relevant_paths = {ref.path for ref in matched_refs if ref.path.startswith("src/")}
    for module in model.modules:
        labels = [
            module.path,
            module.name,
            *(item.name for item in module.classes),
            *(item.qualname for item in module.classes),
            *(item.name for item in module.functions),
            *(item.qualname for item in module.functions),
            *(method.name for item in module.classes for method in item.methods),
            *(method.qualname for item in module.classes for method in item.methods),
        ]
        if _matches_terms(labels, terms):
            relevant_paths.add(module.path)
    relevant_modules = [item for item in model.modules if item.path in relevant_paths]
    if not relevant_modules:
        relevant_modules = model.modules
    relevant_model = model.model_copy(update={"modules": relevant_modules})
    relevant_source = {path: source[path] for path in sorted(relevant_paths) if path in source}
    structure = design.model_copy(update={"decisions": []})
    return "\n\n".join(
        [
            f"Approved requirements:\n{render_requirements(requirements)}",
            f"Approved design:\n{design_json(structure)}",
            f"Approved decision log:\n{decision_log(design.decisions)}",
            f"Current validated code plan:\n{plan.model_dump_json(indent=2)}",
            f"Relevant current code model:\n{relevant_model.model_dump_json(indent=2)}",
            "Relevant trace references:\n"
            + json.dumps([item.model_dump(mode="json") for item in matched_refs], indent=2),
            "Relevant source files:\n" + json.dumps(relevant_source, indent=2),
            f"The developer asks:\n{message}",
        ]
    )


def _matches_terms(values: list[str], terms: set[str]) -> bool:
    return any(term in value.casefold() for value in values for term in terms)


def _plan_task(requirements: RequirementsDoc, design: DesignModel) -> str:
    structure = design.model_copy(update={"decisions": []})
    return "\n\n".join(
        [
            "Create a complete Python code-generation plan from these approved inputs.",
            f"Approved requirements:\n{render_requirements(requirements)}",
            f"Approved design:\n{design_json(structure)}",
            f"Approved decision log:\n{decision_log(design.decisions)}",
        ]
    )


def _writer_task(
    plan: CodePlan,
    unit: GenerationUnit,
    requirements: RequirementsDoc,
    design: DesignModel,
    contracts: dict[str, CodeContract],
) -> str:
    design_slice = _component_design_slice(unit, design)
    dependency_contracts = [contracts[name] for name in unit.depends_on if name in contracts]
    mandatory_paths = "\n".join(f"- {file.path}" for file in unit.files)
    obligations = _generation_obligations(unit, design)
    return "\n\n".join(
        [
            f"Generation unit: {unit.component}",
            f"Complete approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design slice:\n{design_json(design_slice)}",
            f"Exact generation unit:\n{unit.model_dump_json(indent=2)}",
            "Public contracts of generated dependencies:\n"
            + CodeContractList(contracts=dependency_contracts).model_dump_json(indent=2),
            f"Project package: {plan.package}",
            f"Mandatory output paths ({len(unit.files)}):\n{mandatory_paths}\n"
            "Return every path exactly once. Before responding, compare your files against "
            "this checklist; do not omit package initialisers or runtime resources.",
            "Mandatory design obligations:\n" + obligations,
        ]
    )


def _generation_obligations(unit: GenerationUnit, design: DesignModel) -> str:
    """Exact typed relations and sequence calls that deterministic checks will enforce."""
    classes = {item.name for item in design.classes if item.stereotype != "external"}
    component = next(item for item in design.components if item.name == unit.component)
    owned = set(component.classes) & classes
    relations = [
        relation
        for relation in design.relations
        if relation.source in owned and relation.target in classes
    ]
    calls: dict[tuple[str, str, str], set[str]] = {}
    for sequence in design.sequences:
        for step in sequence.steps:
            if step.kind not in {"call", "async"} or step.source not in owned:
                continue
            if step.target not in classes:
                continue
            calls.setdefault(
                (step.source, step.target, step.message.partition("(")[0].strip()), set()
            ).add(sequence.name)
    lines = ["Implemented in this unit: " + (", ".join(sorted(owned)) or "none")]
    if relations:
        lines.append("Typed relations (declare the target attribute on the source class):")
        lines += [
            f"- {relation.source}.{relation.label or relation.target}: "
            f"{relation.target} ({relation.kind}, target multiplicity "
            f"{relation.target_multiplicity or 'unspecified'})"
            for relation in relations
        ]
    if calls:
        lines.append("Direct sequence calls (source method must contain the exact call):")
        lines += [
            f"- {'/'.join(sorted(sequences))}: {source}.method() calls {target}.{operation}(...)"
            for (source, target, operation), sequences in sorted(calls.items())
        ]
    return "\n".join(lines)


def _component_design_slice(unit: GenerationUnit, design: DesignModel) -> DesignModel:
    component = next(item for item in design.components if item.name == unit.component)
    class_names = set(component.classes)
    use_case_ids = {use_case for file in unit.files for use_case in file.use_cases}
    requirement_ids = {requirement for file in unit.files for requirement in file.requirements}
    relevant_refs = {
        *(f"class:{name}" for name in class_names),
        f"component:{unit.component}",
        *use_case_ids,
        *(f"use-case:{use_case}" for use_case in use_case_ids),
    }
    return DesignModel(
        use_cases=[item for item in design.use_cases if item.id in use_case_ids],
        classes=[item for item in design.classes if item.name in class_names],
        relations=[item for item in design.relations if item.source in class_names],
        sequences=[item for item in design.sequences if item.use_case in use_case_ids],
        components=[component],
        decisions=[
            item
            for item in design.decisions
            if (set(item.requirements) & requirement_ids) or (set(item.elements) & relevant_refs)
        ],
    )


class CodeContractList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contracts: list[CodeContract]


def _validate_generated_unit(unit: GenerationUnit, generated: GeneratedUnit) -> None:
    """Every planned file must be there; an extra file or a wrong component label is ignored
    (the call was for this unit, and only planned paths are read from the answer)."""
    expected = {file.path for file in unit.files}
    actual = {file.path for file in generated.files}
    missing = sorted(expected - actual)
    if missing:
        raise GateError(
            f"writer for {unit.component} returned invalid paths: planned files missing "
            f"{missing}, found {sorted(actual)}"
        )


def _review_task(
    draft: CodeDraft,
    unit: GenerationUnit,
    requirements: RequirementsDoc,
    design: DesignModel,
    deterministic: list[CodeFinding],
) -> str:
    unit_paths = {file.path for file in unit.files}
    source = {path: content for path, content in draft.files.items() if path in unit_paths}
    design_slice = design_json(_component_design_slice(unit, design))
    return "\n\n".join(
        [
            f"Review component: {unit.component}",
            f"Complete approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design slice:\n{design_slice}",
            f"Global code plan:\n{draft.plan.model_dump_json(indent=2)}",
            "Deterministic check summary:\n"
            + json.dumps([item.model_dump(mode="json") for item in deterministic], indent=2),
            f"Exact generation unit:\n{unit.model_dump_json(indent=2)}",
            "Component source files:\n" + json.dumps(source, indent=2),
        ]
    )


def _edit_task(
    plan: CodePlan,
    unit: GenerationUnit,
    requirements: RequirementsDoc,
    design: DesignModel,
    files: dict[str, str],
    errors: list[CodeFinding],
) -> str:
    unit_paths = {file.path for file in unit.files}
    source = {path: content for path, content in files.items() if path in unit_paths}
    design_slice = design_json(_component_design_slice(unit, design))
    return "\n\n".join(
        [
            f"Repair component: {unit.component}",
            f"Complete approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design slice:\n{design_slice}",
            f"Global code plan:\n{plan.model_dump_json(indent=2)}",
            f"Exact generation unit:\n{unit.model_dump_json(indent=2)}",
            "Errors to repair:\n"
            + json.dumps([item.model_dump(mode="json") for item in errors], indent=2),
            "Mandatory design obligations:\n" + _generation_obligations(unit, design),
            "Current component source files:\n" + json.dumps(source, indent=2),
        ]
    )


def _validate_review(unit: GenerationUnit, review: CodeReview) -> CodeReview:
    """A reviewer's finding about another component's file is dropped, not fatal: reviews are
    advice, and the other component has its own review (audit after the tic-tac-toe walkthrough)."""
    allowed = {file.path for file in unit.files}
    kept = [item for item in review.findings if item.path is None or item.path in allowed]
    return review.model_copy(update={"findings": kept})


def _advisory(finding: CodeFinding) -> CodeFinding:
    if finding.severity != "error":
        return finding
    return finding.model_copy(
        update={"severity": "warning", "message": f"(reviewer, not verified) {finding.message}"}
    )


def _validate_repair(unit: GenerationUnit, response: CodeEdits, files: dict[str, str]) -> CodeEdits:
    """Only the unit's existing files may be repaired; edits to anything else are dropped (the
    checks decide afterwards whether the repair was enough)."""
    allowed = {file.path for file in unit.files}
    kept = [item for item in response.edits if item.path in allowed and item.path in files]
    return response.model_copy(update={"edits": kept})


def _errors_by_component(
    plan: CodePlan, assessment: CodeAssessment
) -> dict[str, list[CodeFinding]]:
    errors: dict[str, list[CodeFinding]] = {}
    for component, findings in assessment.reviews.items():
        errors[component] = [item for item in findings if item.severity == "error"]
    for finding in assessment.deterministic:
        if finding.severity != "error":
            continue
        for component in _finding_components(plan, finding):
            errors.setdefault(component, []).append(finding)
    return {
        component: _merge_findings(findings) for component, findings in errors.items() if findings
    }


def _finding_components(plan: CodePlan, finding: CodeFinding) -> set[str]:
    if finding.path is not None:
        direct = {
            unit.component
            for unit in plan.units
            if finding.path in {file.path for file in unit.files}
        }
        if direct:
            return direct
    references = {finding.design_ref} if finding.design_ref is not None else set()
    if finding.element:
        class_name = finding.element.split("->", 1)[0].split(".", 1)[0]
        references.add(f"class:{class_name}")
    matched = {
        unit.component
        for unit in plan.units
        for file in unit.files
        if references & ({*file.design_elements, *file.requirements, *file.use_cases})
    }
    return matched or {unit.component for unit in plan.units}


def _merge_findings(findings: list[CodeFinding]) -> list[CodeFinding]:
    unique = {item.model_dump_json(): item for item in findings}
    return sorted(
        unique.values(),
        key=lambda item: (
            item.rule,
            item.path or "",
            item.element or "",
            item.design_ref or "",
            item.message,
            item.severity,
        ),
    )


def _finding_text(finding: CodeFinding) -> str:
    location = finding.path or finding.element or finding.design_ref or "generated project"
    return f"{finding.rule} ({location}): {finding.message}"
