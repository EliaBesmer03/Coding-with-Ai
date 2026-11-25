"""P2: the design phase agent (see SPEC-design.md).

Control flow is plain Python; four stage agents only produce parts of the design model:
use cases → domain → behaviour → architecture → merge + IDs → checks + critic → the earliest
affected stage and every later one once more → render → save in one commit.
No agent writes Mermaid.
"""

from pydantic import BaseModel

from aise.core import AgentSpec, ModelRole
from aise.phases.design.checks import STAGES, Finding, Stage, check
from aise.phases.design.ids import assign_design_ids, highest_design_ids
from aise.phases.design.model import (
    DESIGN_FILE,
    Actor,
    Component,
    Decision,
    DesignClass,
    DesignModel,
    Node,
    Operation,
    Relation,
    Sequence,
    UseCase,
    load_model,
    model_text,
)
from aise.phases.design.render import GENERATED, render
from aise.store import Commit, FileChange
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import GateError, Phase, PhaseContext, PhaseOutcome


class UseCasesOutput(BaseModel):
    actors: list[Actor] = []
    use_cases: list[UseCase] = []
    decisions: list[Decision] = []


class DomainOutput(BaseModel):
    classes: list[DesignClass] = []
    relations: list[Relation] = []
    decisions: list[Decision] = []


class AddedOperation(BaseModel):
    class_name: str
    operation: Operation


class BehaviourOutput(BaseModel):
    sequences: list[Sequence] = []
    operations: list[AddedOperation] = []  # operations the sequences need but classes lack
    decisions: list[Decision] = []


class ArchitectureOutput(BaseModel):
    components: list[Component] = []
    nodes: list[Node] = []
    decisions: list[Decision] = []


StageOutput = UseCasesOutput | DomainOutput | BehaviourOutput | ArchitectureOutput

# in the order of checks.STAGES
STAGE_AGENTS: list[tuple[AgentSpec, type[StageOutput]]] = [
    (AgentSpec(name="design-usecases", prompt="design/usecases", role=ModelRole.REASONING),
     UseCasesOutput),
    (AgentSpec(name="design-domain", prompt="design/domain", role=ModelRole.REASONING),
     DomainOutput),
    (AgentSpec(name="design-behaviour", prompt="design/behaviour", role=ModelRole.REASONING),
     BehaviourOutput),
    (AgentSpec(name="design-architecture", prompt="design/architecture",
               role=ModelRole.REASONING), ArchitectureOutput),
]  # fmt: skip
CRITIC = AgentSpec(name="design-critic", prompt="design/critic", role=ModelRole.REASONING)
DISCUSS = AgentSpec(name="design-agent", prompt="design/discuss", role=ModelRole.REASONING)


class CriticReview(BaseModel):
    findings: list[Finding] = []


class DesignAgent:
    phase = Phase.DESIGN

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        model, remaining = await self._pipeline(ctx, previous=None, instruction=None)
        commit = self._save(ctx, model, None, "Draft design")
        return PhaseOutcome(summary=_summary(model) + _remaining(remaining), commit=commit)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        """Run the pipeline again with the current model and the instruction as context
        (P3 replaces this with targeted edits)."""
        previous = load_model(ctx.workspace)
        model, remaining = await self._pipeline(ctx, previous, instruction)
        commit = self._save(ctx, model, previous, f"Revise design: {instruction[:60]}")
        summary = _summary(model).replace("Designed ", "Revised the design: ", 1)
        return PhaseOutcome(summary=summary + _remaining(remaining), commit=commit)

    def validate_approval(self, ctx: PhaseContext) -> None:
        """A design with check errors would only fail later in code generation (P4)."""
        model = load_model(ctx.workspace)
        if model is None:
            return
        errors = [f for f in check(model, ctx.workspace.requirements()) if f.severity == "error"]
        if errors:
            listed = "; ".join(f"{_describe(f)}: {f.message}" for f in errors)
            raise GateError(f"the design still has {len(errors)} error(s): {listed}")

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        """Answer about the current design from its decision log; never changes anything."""
        model = load_model(ctx.workspace)
        if model is None:
            return "There is no design yet. Start the design phase to create one."
        rest = model.model_copy(update={"decisions": []})
        task = (
            f"{_task(ctx.workspace.requirements(), DesignModel(), None, None)}\n\n"
            f"Current design:\n{design_json(rest)}\n\n"
            f"Decision log:\n{decision_log(model.decisions)}\n\n"
            f"The developer asks:\n{message}"
        )
        result = await ctx.runner.run(DISCUSS, task, project_name=ctx.workspace.info.name)
        return result.output

    async def _pipeline(
        self, ctx: PhaseContext, previous: DesignModel | None, instruction: str | None
    ) -> tuple[DesignModel, list[Finding]]:
        """Stages → checks + critic → affected stages once more → remaining check findings."""
        run = _Run(ctx, ctx.workspace.requirements(), previous, instruction)
        outputs = await run.stages([], 0, {})
        model = run.finish(outputs)

        review_task = (
            f"{_task(run.requirements, DesignModel(), None, None)}\n\n"
            f"Design to review:\n{design_json(model)}"
        )
        review = await ctx.runner.run_structured(
            CRITIC, review_task, CriticReview, project_name=ctx.workspace.info.name
        )
        findings = [*check(model, run.requirements), *review.findings]
        feedback: dict[Stage, list[Finding]] = {}
        for finding in findings:
            if finding.stage is not None:
                feedback.setdefault(finding.stage, []).append(finding)
        if not feedback:
            return model, findings

        start = min(STAGES.index(stage) for stage in feedback)
        outputs = await run.stages(outputs, start, feedback)
        model = run.finish(outputs)
        remaining = check(model, run.requirements)

        # Errors that survived get one more, targeted round (found in the habit-tracker
        # walkthrough: a component cycle went to review and only a human asked for its fix).
        errors: dict[Stage, list[Finding]] = {}
        for finding in remaining:
            if finding.severity == "error" and finding.stage is not None:
                errors.setdefault(finding.stage, []).append(finding)
        if not errors:
            return model, remaining
        start = min(STAGES.index(stage) for stage in errors)
        outputs = await run.stages(outputs, start, errors, still=True)
        model = run.finish(outputs)
        return model, check(model, run.requirements)

    def _save(
        self, ctx: PhaseContext, model: DesignModel, previous: DesignModel | None, reason: str
    ) -> Commit:
        model = model.model_copy(update={"version": (previous.version if previous else 0) + 1})
        views = render(model)
        changes = [FileChange(path=DESIGN_FILE, content=model_text(model))]
        changes += [FileChange(path=p, content=t) for p, t in views.items()]
        for path in ctx.workspace.files():
            stale = path.startswith("design/") and path.endswith(".mmd") and path not in views
            if stale and GENERATED.strip() in ctx.workspace.read(path):
                changes.append(FileChange(path=path, content=None))
        return ctx.workspace.save(changes, ctx.author, reason)


class _Run:
    """One pass through the stages: shared inputs and the use case numbering."""

    def __init__(
        self,
        ctx: PhaseContext,
        requirements: RequirementsDoc,
        previous: DesignModel | None,
        instruction: str | None,
    ) -> None:
        self.ctx, self.requirements = ctx, requirements
        self.previous, self.instruction = previous, instruction
        self.highest = highest_design_ids(ctx.workspace)

    async def stages(
        self,
        outputs: list[StageOutput],
        start: int,
        feedback: dict[Stage, list[Finding]],
        still: bool = False,
    ) -> list[StageOutput]:
        """Run the stages from `start` on; earlier outputs are kept, later ones redone with
        their own output and findings as feedback."""
        outputs = list(outputs)
        for index in range(start, len(STAGE_AGENTS)):
            spec, output_type = STAGE_AGENTS[index]
            task = _task(
                self.requirements, _merge(outputs[:index]), self.previous, self.instruction
            )
            if index < len(outputs):
                task += _redo(outputs[index], feedback.get(STAGES[index], []), still)
            output = await self.ctx.runner.run_structured(
                spec, task, output_type, project_name=self.ctx.workspace.info.name
            )
            if index == 0:  # later stages refer to the final use case IDs
                output = self._number_use_cases(output, outputs[0] if outputs else None)
            outputs[index : index + 1] = [output]
        return outputs

    def _number_use_cases(self, output: StageOutput, before: StageOutput | None) -> StageOutput:
        known = [*(self.previous.use_cases if self.previous else [])]
        if isinstance(before, UseCasesOutput):
            known += before.use_cases
        numbered = assign_design_ids(_merge([output]), DesignModel(use_cases=known), self.highest)
        return output.model_copy(update={"use_cases": numbered.use_cases})

    def finish(self, outputs: list[StageOutput]) -> DesignModel:
        merged = _merge(outputs)
        known = DesignModel(
            use_cases=merged.use_cases,
            decisions=self.previous.decisions if self.previous else [],
        )
        return assign_design_ids(merged, known, self.highest)


def _redo(output: StageOutput, findings: list[Finding], still: bool = False) -> str:
    text = f"\n\nYour previous output:\n{output.model_dump_json(indent=1, exclude_defaults=True)}"
    if not findings:
        return text + (
            "\n\nThe earlier stages were revised. Return your complete output again, updated to "
            "stay consistent with the earlier stages."
        )
    lines = "\n".join(f"- {_describe(f)}: {f.message}" for f in findings)
    if still:
        return (
            f"{text}\n\nThese errors are still there after your last correction. Fix exactly "
            f"these, changing as little else as possible, and return your complete output:\n{lines}"
        )
    return f"{text}\n\nFix these findings and return your complete improved output:\n{lines}"


def decision_log(decisions: list[Decision]) -> str:
    if not decisions:
        return "(no decisions recorded)"
    entries = []
    for d in decisions:
        lines = [f"{d.id} · {d.title}", f"Context: {d.context}", f"Decision: {d.decision}"]
        if d.alternatives:
            lines.append(f"Alternatives: {'; '.join(d.alternatives)}")
        if d.consequences:
            lines.append(f"Consequences: {d.consequences}")
        if d.elements or d.requirements:
            lines.append(f"Affects: {', '.join([*d.elements, *d.requirements])}")
        entries.append("\n".join(lines))
    return "\n\n".join(entries)


def _describe(finding: Finding) -> str:
    return f"{finding.rule} ({finding.element})" if finding.element else finding.rule


def _remaining(findings: list[Finding]) -> str:
    if not findings:
        return ""
    noun = "issue" if len(findings) == 1 else "issues"
    lines = "\n".join(f"- {_describe(f)}: {f.message}" for f in findings)
    return f"\n{len(findings)} {noun} remaining after review:\n{lines}"


def _merge(outputs: list[StageOutput]) -> DesignModel:
    model = DesignModel()
    for output in outputs:
        model.decisions += output.decisions
        match output:
            case UseCasesOutput():
                model.actors, model.use_cases = output.actors, output.use_cases
            case DomainOutput():
                model.classes, model.relations = output.classes, output.relations
            case BehaviourOutput():
                model.sequences = output.sequences
                _add_operations(model, output.operations)
            case ArchitectureOutput():
                model.components, model.nodes = output.components, output.nodes
    return model


def _add_operations(model: DesignModel, added: list[AddedOperation]) -> None:
    classes = {c.name: c for c in model.classes}
    for item in added:
        cls = classes.get(item.class_name)
        if cls is not None and all(op.name != item.operation.name for op in cls.operations):
            classes[item.class_name] = cls = cls.model_copy(
                update={"operations": [*cls.operations, item.operation]}
            )
    model.classes = [classes[c.name] for c in model.classes]


def design_json(model: DesignModel) -> str:
    return model.model_dump_json(indent=1, exclude_defaults=True)


def _task(
    requirements: RequirementsDoc,
    so_far: DesignModel,
    previous: DesignModel | None,
    instruction: str | None,
) -> str:
    parts = [f"Approved requirements:\n{render_requirements(requirements)}"]
    if previous is not None:
        parts.append(
            "Current design (keep the names and IDs of everything that does not change):\n"
            + design_json(previous)
        )
    if instruction:
        parts.append(f"Change requested by the developer:\n{instruction}")
    if so_far != DesignModel():
        parts.append(f"Design from the earlier stages:\n{design_json(so_far)}")
    return "\n\n".join(parts)


def _count(number: int, noun: str, plural: str = "") -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {plural or noun + 's'}"


def _summary(model: DesignModel) -> str:
    return (
        f"Designed {_count(len(model.use_cases), 'use case')}, "
        f"{_count(len(model.classes), 'class', 'classes')}, "
        f"{_count(len(model.sequences), 'sequence')}, "
        f"{_count(len(model.components), 'component')} and "
        f"{_count(len(model.decisions), 'decision')}."
    )
