"""P2: the design phase agent (see SPEC-design.md).

Control flow is plain Python; four stage agents only produce parts of the design model:
use cases → domain → behaviour → architecture → merge + IDs → render → save in one commit.
No agent writes Mermaid.
"""

from pydantic import BaseModel

from aise.core import AgentSpec, ModelRole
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
    model_text,
)
from aise.phases.design.render import GENERATED, render
from aise.store import Commit, FileChange
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import Phase, PhaseContext, PhaseOutcome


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

STAGES: list[tuple[AgentSpec, type[StageOutput]]] = [
    (AgentSpec(name="design-usecases", prompt="design/usecases", role=ModelRole.REASONING),
     UseCasesOutput),
    (AgentSpec(name="design-domain", prompt="design/domain", role=ModelRole.REASONING),
     DomainOutput),
    (AgentSpec(name="design-behaviour", prompt="design/behaviour", role=ModelRole.REASONING),
     BehaviourOutput),
    (AgentSpec(name="design-architecture", prompt="design/architecture",
               role=ModelRole.REASONING), ArchitectureOutput),
]  # fmt: skip


class DesignAgent:
    phase = Phase.DESIGN

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        model = await self._pipeline(ctx, previous=None, instruction=None)
        commit = self._save(ctx, model, None, "Draft design")
        return PhaseOutcome(summary=_summary(model), commit=commit)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        raise NotImplementedError  # Task 7

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        raise NotImplementedError  # Task 7

    async def _pipeline(
        self, ctx: PhaseContext, previous: DesignModel | None, instruction: str | None
    ) -> DesignModel:
        requirements = ctx.workspace.requirements()
        highest = highest_design_ids(ctx.workspace)
        outputs: list[StageOutput] = []
        for index, (spec, output_type) in enumerate(STAGES):
            task = _task(requirements, _merge(outputs), previous, instruction)
            output = await ctx.runner.run_structured(
                spec, task, output_type, project_name=ctx.workspace.info.name
            )
            if index == 0:  # later stages refer to the final use case IDs
                numbered = assign_design_ids(_merge([output]), previous, highest)
                output = output.model_copy(update={"use_cases": numbered.use_cases})
            outputs.append(output)
        return self._finish(outputs, previous, highest)

    def _finish(
        self, outputs: list[StageOutput], previous: DesignModel | None, highest: dict[str, int]
    ) -> DesignModel:
        merged = _merge(outputs)
        known = DesignModel(
            use_cases=merged.use_cases, decisions=previous.decisions if previous else []
        )
        return assign_design_ids(merged, known, highest)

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


def _design_json(model: DesignModel) -> str:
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
            + _design_json(previous)
        )
    if instruction:
        parts.append(f"Change requested by the developer:\n{instruction}")
    if so_far != DesignModel():
        parts.append(f"Design from the earlier stages:\n{_design_json(so_far)}")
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
