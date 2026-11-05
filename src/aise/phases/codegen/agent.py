"""P4 code agent orchestration: approved design to an in-memory generated project."""

import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from aise.core import AgentSpec, ModelRole
from aise.phases.codegen.checks import check_code
from aise.phases.codegen.edits import EditConflictError, apply_edits
from aise.phases.codegen.models import (
    CodeContract,
    CodeFinding,
    CodePlan,
    FileEdit,
    GeneratedFile,
    GenerationUnit,
    ReplaceFile,
)
from aise.phases.codegen.planning import check_plan, code_contract, ordered_units
from aise.phases.codegen.render import render_pyproject, render_readme
from aise.phases.design.agent import decision_log, design_json
from aise.phases.design.checks import check as check_design
from aise.phases.design.model import DesignModel, DesignModelError, load_model
from aise.store import ArtifactKind, FileChange
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import GateError, Phase, PhaseContext, PhaseOutcome

PLANNER = AgentSpec(name="code-planner", prompt="codegen/plan", role=ModelRole.REASONING)
WRITER = AgentSpec(name="code-writer", prompt="codegen/write", role=ModelRole.CODING)
REVIEWER = AgentSpec(name="code-reviewer", prompt="codegen/review", role=ModelRole.REASONING)
EDITOR = AgentSpec(name="code-editor", prompt="codegen/edit", role=ModelRole.CODING)


class GeneratedUnit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component: str
    files: list[GeneratedFile] = Field(min_length=1)


class CodeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[CodeFinding] = Field(default_factory=list)


class CodeEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edits: list[FileEdit] = Field(min_length=1)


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

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        draft = await self._generate(ctx)
        repaired = await self._repair(ctx, draft, await self._review(ctx, draft))
        errors = [item for item in repaired.assessment.findings if item.severity == "error"]
        if errors:
            details = "; ".join(_finding_text(item) for item in errors)
            raise GateError(f"generated code remains invalid after one repair pass: {details}")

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
        for unit in ordered_units(plan):
            task = _writer_task(plan, unit, requirements, design, contracts)
            generated = await ctx.runner.run_structured(
                WRITER, task, GeneratedUnit, project_name=ctx.workspace.info.name
            )
            _validate_generated_unit(unit, generated)
            generated_by_path = {item.path: item for item in generated.files}
            for planned_file in unit.files:
                generated_file = generated_by_path[planned_file.path]
                files[generated_file.path] = generated_file.content
            model = ctx.adapter.code_model(files)
            contracts[unit.component] = code_contract(unit, model)
        files["pyproject.toml"] = render_pyproject(plan)
        files["README.md"] = render_readme(plan, [])
        return CodeDraft(base_sha=base_sha, plan=plan, files=files)

    async def _review(self, ctx: PhaseContext, draft: CodeDraft) -> CodeAssessment:
        requirements, design = _approved_inputs(ctx)
        model = ctx.adapter.code_model(draft.files)
        deterministic = check_code(draft.plan, design, requirements, draft.files, model)
        reviews: dict[str, list[CodeFinding]] = {}
        for unit in ordered_units(draft.plan):
            task = _review_task(draft, unit, requirements, design, deterministic)
            review = await ctx.runner.run_structured(
                REVIEWER, task, CodeReview, project_name=ctx.workspace.info.name
            )
            _validate_review(unit, review)
            reviews[unit.component] = review.findings
        return CodeAssessment(deterministic=deterministic, reviews=reviews)

    async def _repair(
        self, ctx: PhaseContext, draft: CodeDraft, assessment: CodeAssessment
    ) -> RepairedCode:
        requirements, design = _approved_inputs(ctx)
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
            _validate_repair(unit, response)
            try:
                applied = apply_edits(files, response.edits)
            except EditConflictError as exc:
                raise GateError(f"repair for {unit.component} conflicts: {exc}") from exc
            if not applied.changed_paths:
                raise GateError(f"repair for {unit.component} changed no source file")
            files = applied.files

        repaired = CodeDraft(base_sha=draft.base_sha, plan=draft.plan, files=files)
        model = ctx.adapter.code_model(files)
        deterministic = check_code(draft.plan, design, requirements, files, model)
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
        problems = check_plan(plan, design, requirements)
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
            problems = check_plan(plan, design, requirements)
        if problems:
            details = "; ".join(f"{item.rule}: {item.message}" for item in problems)
            raise GateError(f"code plan remains invalid after one correction: {details}")
        return plan


def _approved_inputs(ctx: PhaseContext) -> tuple[RequirementsDoc, DesignModel]:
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
    pending = ctx.workspace.uncommitted_changes()
    if pending:
        raise GateError(f"workspace has uncommitted changes: {pending}")
    existing = [
        path
        for path in ctx.workspace.files(ArtifactKind.CODE)
        if path.startswith("src/") and not _placeholder_source(ctx.workspace.read(path))
    ]
    if existing:
        raise GateError(f"existing source must be adopted or removed before generation: {existing}")
    return requirements, design


def _placeholder_source(text: str) -> bool:
    meaningful = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return not meaningful or meaningful == ["pass"] or meaningful == ["..."]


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
    return "\n\n".join(
        [
            f"Generation unit: {unit.component}",
            f"Complete approved requirements:\n{render_requirements(requirements)}",
            f"Relevant approved design slice:\n{design_json(design_slice)}",
            f"Exact generation unit:\n{unit.model_dump_json(indent=2)}",
            "Public contracts of generated dependencies:\n"
            + CodeContractList(contracts=dependency_contracts).model_dump_json(indent=2),
            f"Project package: {plan.package}",
        ]
    )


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
    expected = sorted(file.path for file in unit.files)
    actual = sorted(file.path for file in generated.files)
    if generated.component != unit.component or actual != expected:
        raise GateError(
            f"writer for {unit.component} returned invalid paths/component: "
            f"expected {expected}, found {actual} for {generated.component}"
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
            "Current component source files:\n" + json.dumps(source, indent=2),
        ]
    )


def _validate_review(unit: GenerationUnit, review: CodeReview) -> None:
    allowed = {file.path for file in unit.files}
    invalid = sorted(
        {
            item.path
            for item in review.findings
            if item.path is not None and item.path not in allowed
        }
    )
    if invalid:
        raise GateError(
            f"reviewer for {unit.component} returned findings for other paths: {invalid}"
        )


def _validate_repair(unit: GenerationUnit, response: CodeEdits) -> None:
    allowed = {file.path for file in unit.files}
    invalid = sorted({item.path for item in response.edits if item.path not in allowed})
    if invalid:
        raise GateError(f"editor for {unit.component} returned edits for other paths: {invalid}")
    non_replacements = [item.path for item in response.edits if not isinstance(item, ReplaceFile)]
    if non_replacements:
        raise GateError(
            f"editor for {unit.component} must replace existing generated files: "
            f"{sorted(non_replacements)}"
        )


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
