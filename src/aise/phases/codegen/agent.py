"""P4 code agent orchestration: approved design to an in-memory generated project."""

from aise.core import AgentSpec, ModelRole
from aise.phases.codegen.models import CodePlan
from aise.phases.codegen.planning import check_plan
from aise.phases.design.agent import decision_log, design_json
from aise.phases.design.checks import check as check_design
from aise.phases.design.model import DesignModel, DesignModelError, load_model
from aise.store import ArtifactKind
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import GateError, Phase, PhaseContext, PhaseOutcome

PLANNER = AgentSpec(name="code-planner", prompt="codegen/plan", role=ModelRole.REASONING)


class CodeAgent:
    phase = Phase.CODE

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        plan = await self._plan(ctx)
        return PhaseOutcome(
            summary=f"Planned {len(plan.units)} code generation units in memory; nothing saved."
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
