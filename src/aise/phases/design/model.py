"""The design model: the single source of truth of P2; the Mermaid views are generated from it.

Names and texts come from LLM agents and are not validated here (any string loads, so a bad
model can be shown and checked); `checks.py` reports problems, `render.py` sanitises."""

from typing import Literal

from pydantic import BaseModel, ValidationError

from aise.store import Workspace
from aise.store.paths import DESIGN_MODEL

DESIGN_FILE = DESIGN_MODEL

Visibility = Literal["public", "private", "protected", "package"]
Stereotype = Literal[
    "entity", "value", "service", "repository", "controller", "interface", "enum", "external"
]
RelationKind = Literal[
    "inheritance", "realization", "association", "aggregation", "composition", "dependency"
]
StepKind = Literal["call", "return", "async", "note"]
ComponentKind = Literal["ui", "service", "database", "external", "library", "cli"]
NodeKind = Literal["container", "host", "browser", "external", "device"]


class DesignModelError(ValueError):
    """design/design.json exists but is not a valid design model."""


class Actor(BaseModel):
    name: str
    description: str = ""


class UseCase(BaseModel):
    id: str  # "UC-1", assigned by code
    name: str
    actors: list[str] = []
    requirements: list[str] = []
    description: str = ""


class Attribute(BaseModel):
    name: str
    type: str
    visibility: Visibility = "public"


class Parameter(BaseModel):
    name: str
    type: str


class Operation(BaseModel):
    name: str
    parameters: list[Parameter] = []
    returns: str | None = None
    visibility: Visibility = "public"


class DesignClass(BaseModel):
    name: str  # PascalCase identifier
    stereotype: Stereotype
    description: str = ""
    attributes: list[Attribute] = []
    operations: list[Operation] = []
    requirements: list[str] = []


class Relation(BaseModel):
    kind: RelationKind
    source: str
    target: str
    label: str = ""
    source_multiplicity: str = ""
    target_multiplicity: str = ""


class Step(BaseModel):
    source: str
    target: str
    message: str  # "complete(task_id)"
    kind: StepKind = "call"
    condition: str = ""


class Sequence(BaseModel):
    name: str  # slug, e.g. "complete-task"
    use_case: str
    participants: list[str] = []
    steps: list[Step] = []


class Component(BaseModel):
    name: str
    kind: ComponentKind
    description: str = ""
    classes: list[str] = []
    depends_on: list[str] = []
    technology: str = ""


class Link(BaseModel):
    node: str
    protocol: str = ""


class Node(BaseModel):
    name: str
    kind: NodeKind
    hosts: list[str] = []  # component names
    technology: str = ""
    connects_to: list[Link] = []


class Decision(BaseModel):
    id: str  # "D-1", assigned by code
    title: str
    context: str = ""
    decision: str
    alternatives: list[str] = []
    consequences: str = ""
    elements: list[str] = []  # "class:TaskService", "UC-2", "component:Storage", …
    requirements: list[str] = []


class DesignModel(BaseModel):
    version: int = 0
    actors: list[Actor] = []
    use_cases: list[UseCase] = []
    classes: list[DesignClass] = []
    relations: list[Relation] = []
    sequences: list[Sequence] = []
    components: list[Component] = []
    nodes: list[Node] = []
    decisions: list[Decision] = []


def model_text(model: DesignModel) -> str:
    """Canonical file content (stable field order, so diffs stay small)."""
    return model.model_dump_json(indent=2) + "\n"


def parse_model(text: str) -> DesignModel:
    try:
        return DesignModel.model_validate_json(text)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'file'}: {e['msg']}" for e in exc.errors()[:5]
        )
        raise DesignModelError(f"{DESIGN_FILE} is not a valid design model: {problems}") from exc


def load_model(workspace: Workspace) -> DesignModel | None:
    if not (workspace.root / DESIGN_FILE).is_file():
        return None
    return parse_model(workspace.read(DESIGN_FILE))
