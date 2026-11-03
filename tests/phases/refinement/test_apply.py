from collections.abc import Callable
from typing import get_args

import pytest

from aise.phases.design.model import (
    Actor,
    Attribute,
    Component,
    DesignClass,
    DesignModel,
    Node,
    Operation,
    Relation,
    Sequence,
    Step,
)
from aise.phases.refinement import EditList, apply
from aise.phases.refinement.edits import (
    AddActor,
    AddAttribute,
    AddClass,
    AddDecision,
    AddOperation,
    AddRelation,
    AddUseCase,
    Edit,
    RemoveActor,
    RemoveAttribute,
    RemoveClass,
    RemoveComponent,
    RemoveDecision,
    RemoveNode,
    RemoveOperation,
    RemoveRelation,
    RemoveSequence,
    RemoveUseCase,
    RenameActor,
    RenameClass,
    RenameComponent,
    SetComponent,
    SetNode,
    SetSequence,
    UpdateAttribute,
    UpdateClass,
    UpdateDecision,
    UpdateOperation,
    UpdateUseCase,
)

from .conftest import model


def cls(m: DesignModel, name: str) -> DesignClass:
    return next(c for c in m.classes if c.name == name)


CASES: list[tuple[Edit, Callable[[DesignModel], bool]]] = [
    (
        AddActor(actor=Actor(name="Admin")),
        lambda m: [a.name for a in m.actors] == ["User", "Admin"],
    ),
    (RenameActor(old="User", new="Owner"), lambda m: m.actors[0].name == "Owner"),
    (RemoveActor(name="User"), lambda m: m.actors == []),
    (
        AddUseCase(name="Delete task", actors=["User"], requirements=["REQ-1"]),
        lambda m: (m.use_cases[-1].id, m.use_cases[-1].name) == ("UC-3", "Delete task"),
    ),
    (
        UpdateUseCase(id="UC-1", name="Create task"),
        lambda m: (m.use_cases[0].name, m.use_cases[0].requirements) == ("Create task", ["REQ-1"]),
    ),
    (RemoveUseCase(id="UC-2"), lambda m: [u.id for u in m.use_cases] == ["UC-1"]),
    (
        AddClass(cls=DesignClass(name="Tag", stereotype="value")),
        lambda m: m.classes[-1].name == "Tag",
    ),
    (
        RenameClass(old="TaskRepository", new="TaskStore"),
        lambda m: m.classes[2].name == "TaskStore",
    ),
    (
        UpdateClass(name="Task", description="A thing to do"),
        lambda m: (
            (cls(m, "Task").description, cls(m, "Task").stereotype) == ("A thing to do", "entity")
        ),
    ),
    (RemoveClass(name="TaskRepository"), lambda m: len(m.classes) == 2),
    (
        AddAttribute(class_name="Task", attribute=Attribute(name="priority", type="int")),
        lambda m: cls(m, "Task").attributes[-1].name == "priority",
    ),
    (
        UpdateAttribute(
            class_name="Task", name="title", attribute=Attribute(name="title", type="Title")
        ),
        lambda m: cls(m, "Task").attributes[1].type == "Title",
    ),
    (
        RemoveAttribute(class_name="Task", name="done"),
        lambda m: [a.name for a in cls(m, "Task").attributes] == ["id", "title"],
    ),
    (
        AddOperation(class_name="Task", operation=Operation(name="reopen")),
        lambda m: [o.name for o in cls(m, "Task").operations] == ["complete", "reopen"],
    ),
    (
        UpdateOperation(
            class_name="TaskService", name="add", operation=Operation(name="add", returns="int")
        ),
        lambda m: cls(m, "TaskService").operations[0].returns == "int",
    ),
    (
        RemoveOperation(class_name="Task", name="complete"),
        lambda m: cls(m, "Task").operations == [],
    ),
    (
        AddRelation(relation=Relation(kind="association", source="TaskService", target="Task")),
        lambda m: len(m.relations) == 3,
    ),
    (
        RemoveRelation(source="TaskService", target="TaskRepository", kind="dependency"),
        lambda m: [r.kind for r in m.relations] == ["aggregation"],
    ),
    (
        SetSequence(sequence=Sequence(name="add-task", use_case="UC-1", participants=["User"])),
        lambda m: m.sequences[0].steps == [] and len(m.sequences) == 2,
    ),
    (
        SetSequence(sequence=Sequence(name="list", use_case="Complete task")),  # by name
        lambda m: (m.sequences[-1].name, m.sequences[-1].use_case) == ("list", "UC-2"),
    ),
    (RemoveSequence(name="add-task"), lambda m: [s.name for s in m.sequences] == ["complete-task"]),
    (
        SetComponent(component=Component(name="Storage", kind="database", technology="JSON")),
        lambda m: (m.components[1].technology, m.components[1].classes) == ("JSON", []),
    ),
    (
        SetComponent(component=Component(name="Api", kind="service")),
        lambda m: m.components[-1].name == "Api",
    ),
    (RenameComponent(old="Storage", new="Store"), lambda m: m.components[1].name == "Store"),
    (RemoveComponent(name="Storage"), lambda m: [c.name for c in m.components] == ["TodoCli"]),
    (SetNode(node=Node(name="Laptop", kind="device")), lambda m: m.nodes[0].kind == "device"),
    (SetNode(node=Node(name="Cloud", kind="external")), lambda m: m.nodes[-1].name == "Cloud"),
    (RemoveNode(name="Laptop"), lambda m: m.nodes == []),
    (
        AddDecision(title="Keep done tasks", decision="Never delete", elements=["class:Task"]),
        lambda m: (m.decisions[-1].id, m.decisions[-1].title) == ("D-2", "Keep done tasks"),
    ),
    (
        UpdateDecision(id="D-1", consequences="Tasks need an id"),
        lambda m: (
            (m.decisions[0].consequences, m.decisions[0].title)
            == ("Tasks need an id", "Task is an entity")
        ),
    ),
    (RemoveDecision(id="D-1"), lambda m: m.decisions == []),
]


@pytest.mark.parametrize(
    ("edit", "expected"), CASES, ids=[f"{e.op}-{i}" for i, (e, _) in enumerate(CASES)]
)
def test_each_edit_type(edit: Edit, expected: Callable[[DesignModel], bool]) -> None:
    before = model()
    applied = apply(before, [edit])
    assert applied.errors == []
    assert expected(applied.model)
    assert len(applied.effects) == 1
    assert before == model()  # the input is not changed


def test_every_edit_type_is_covered() -> None:
    union = get_args(Edit)[0]
    all_ops = {kind.model_fields["op"].default for kind in get_args(union)}
    assert {e.op for e, _ in CASES} == all_ops


@pytest.mark.parametrize(
    "edit",
    [
        RenameActor(old="Ghost", new="X"),
        RemoveUseCase(id="UC-9"),
        UpdateClass(name="Ghost"),
        AddClass(cls=DesignClass(name="Task", stereotype="value")),  # duplicate
        RenameClass(old="Task", new="TaskService"),  # target exists
        AddAttribute(class_name="Task", attribute=Attribute(name="title", type="str")),
        UpdateOperation(class_name="Task", name="ghost", operation=Operation(name="x")),
        AddRelation(relation=Relation(kind="association", source="Task", target="Ghost")),
        RemoveRelation(source="Task", target="TaskService", kind="dependency"),
        SetSequence(sequence=Sequence(name="x", use_case="UC-9")),
        RemoveNode(name="Ghost"),
        UpdateDecision(id="D-9", title="x"),
    ],
    ids=lambda e: e.op,
)
def test_an_edit_on_something_missing_is_an_error_and_changes_nothing(edit: Edit) -> None:
    before = model()
    applied = apply(before, [edit])
    assert applied.model == before
    assert applied.effects == []
    assert len(applied.errors) == 1 and applied.errors[0].startswith(f"{edit.op}: ")


def test_good_edits_still_apply_around_a_bad_one() -> None:
    applied = apply(
        model(),
        [
            AddAttribute(class_name="Task", attribute=Attribute(name="priority", type="int")),
            RemoveClass(name="Ghost"),
            AddOperation(class_name="Task", operation=Operation(name="reopen")),
        ],
    )
    task = cls(applied.model, "Task")
    assert [a.name for a in task.attributes][-1] == "priority"
    assert [o.name for o in task.operations] == ["complete", "reopen"]
    assert applied.errors == ["remove_class: there is no class 'Ghost'"]
    assert len(applied.effects) == 2


def test_no_edits_is_the_identity() -> None:
    assert apply(model(), []).model == model()


def test_new_ids_continue_above_the_highest_ever_used() -> None:
    applied = apply(
        model(),
        [AddUseCase(name="a"), AddUseCase(name="b"), AddDecision(title="t", decision="d")],
        highest={"UC": 7, "D": 4},
    )
    assert [u.id for u in applied.model.use_cases][-2:] == ["UC-8", "UC-9"]
    assert applied.model.decisions[-1].id == "D-5"


def test_a_sequence_may_refer_to_a_use_case_added_in_the_same_change() -> None:
    applied = apply(
        model(),
        [
            AddUseCase(name="Delete task", actors=["User"]),
            SetSequence(
                sequence=Sequence(
                    name="delete-task",
                    use_case="Delete task",
                    steps=[Step(source="User", target="TaskService", message="delete(task_id)")],
                )
            ),
        ],
    )
    assert applied.errors == []
    assert applied.model.sequences[-1].use_case == "UC-3"


def test_edits_round_trip_as_json() -> None:
    edits = EditList(
        edits=[RenameClass(old="Task", new="TodoItem"), AddUseCase(name="x"), RemoveNode(name="n")]
    )
    assert EditList.model_validate_json(edits.model_dump_json()) == edits
