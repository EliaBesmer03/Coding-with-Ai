"""Edit operations: the only way an agent changes the design (P3). Small, typed, explainable."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from aise.phases.design.model import (
    Actor,
    Attribute,
    Component,
    DesignClass,
    Node,
    Operation,
    Relation,
    RelationKind,
    Sequence,
    Stereotype,
)


class AddActor(BaseModel):
    op: Literal["add_actor"] = "add_actor"
    actor: Actor


class RenameActor(BaseModel):
    op: Literal["rename_actor"] = "rename_actor"
    old: str
    new: str


class RemoveActor(BaseModel):
    op: Literal["remove_actor"] = "remove_actor"
    name: str


class AddUseCase(BaseModel):
    op: Literal["add_use_case"] = "add_use_case"
    name: str
    actors: list[str] = []
    requirements: list[str] = []
    description: str = ""


class UpdateUseCase(BaseModel):
    op: Literal["update_use_case"] = "update_use_case"
    id: str
    name: str | None = None
    actors: list[str] | None = None
    requirements: list[str] | None = None
    description: str | None = None


class RemoveUseCase(BaseModel):
    op: Literal["remove_use_case"] = "remove_use_case"
    id: str


class AddClass(BaseModel):
    op: Literal["add_class"] = "add_class"
    cls: DesignClass


class RenameClass(BaseModel):
    op: Literal["rename_class"] = "rename_class"
    old: str
    new: str


class UpdateClass(BaseModel):
    op: Literal["update_class"] = "update_class"
    name: str
    stereotype: Stereotype | None = None
    description: str | None = None
    requirements: list[str] | None = None


class RemoveClass(BaseModel):
    op: Literal["remove_class"] = "remove_class"
    name: str


class AddAttribute(BaseModel):
    op: Literal["add_attribute"] = "add_attribute"
    class_name: str
    attribute: Attribute


class UpdateAttribute(BaseModel):
    op: Literal["update_attribute"] = "update_attribute"
    class_name: str
    name: str
    attribute: Attribute  # the new attribute (may have a new name)


class RemoveAttribute(BaseModel):
    op: Literal["remove_attribute"] = "remove_attribute"
    class_name: str
    name: str


class AddOperation(BaseModel):
    op: Literal["add_operation"] = "add_operation"
    class_name: str
    operation: Operation


class UpdateOperation(BaseModel):
    op: Literal["update_operation"] = "update_operation"
    class_name: str
    name: str
    operation: Operation  # the new operation (may have a new name)


class RemoveOperation(BaseModel):
    op: Literal["remove_operation"] = "remove_operation"
    class_name: str
    name: str


class AddRelation(BaseModel):
    op: Literal["add_relation"] = "add_relation"
    relation: Relation


class RemoveRelation(BaseModel):
    op: Literal["remove_relation"] = "remove_relation"
    source: str
    target: str
    kind: RelationKind


class SetSequence(BaseModel):
    """Add a sequence or replace the one with the same name (steps are ordered, so whole)."""

    op: Literal["set_sequence"] = "set_sequence"
    sequence: Sequence  # use_case: a UC-n, or the name of a use case added in this change


class RemoveSequence(BaseModel):
    op: Literal["remove_sequence"] = "remove_sequence"
    name: str


class SetComponent(BaseModel):
    op: Literal["set_component"] = "set_component"
    component: Component


class RenameComponent(BaseModel):
    op: Literal["rename_component"] = "rename_component"
    old: str
    new: str


class RemoveComponent(BaseModel):
    op: Literal["remove_component"] = "remove_component"
    name: str


class SetNode(BaseModel):
    op: Literal["set_node"] = "set_node"
    node: Node


class RemoveNode(BaseModel):
    op: Literal["remove_node"] = "remove_node"
    name: str


class AddDecision(BaseModel):
    op: Literal["add_decision"] = "add_decision"
    title: str
    context: str = ""
    decision: str
    alternatives: list[str] = []
    consequences: str = ""
    elements: list[str] = []
    requirements: list[str] = []


class UpdateDecision(BaseModel):
    op: Literal["update_decision"] = "update_decision"
    id: str
    title: str | None = None
    context: str | None = None
    decision: str | None = None
    alternatives: list[str] | None = None
    consequences: str | None = None
    elements: list[str] | None = None
    requirements: list[str] | None = None


class RemoveDecision(BaseModel):
    op: Literal["remove_decision"] = "remove_decision"
    id: str


Edit = Annotated[
    AddActor | RenameActor | RemoveActor
    | AddUseCase | UpdateUseCase | RemoveUseCase
    | AddClass | RenameClass | UpdateClass | RemoveClass
    | AddAttribute | UpdateAttribute | RemoveAttribute
    | AddOperation | UpdateOperation | RemoveOperation
    | AddRelation | RemoveRelation
    | SetSequence | RemoveSequence
    | SetComponent | RenameComponent | RemoveComponent
    | SetNode | RemoveNode
    | AddDecision | UpdateDecision | RemoveDecision,
    Field(discriminator="op"),
]  # fmt: skip


class EditList(BaseModel):
    """Container to (de)serialise edits, e.g. in a proposal payload."""

    edits: list[Edit] = []
