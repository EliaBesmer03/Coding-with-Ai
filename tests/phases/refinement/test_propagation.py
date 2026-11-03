import re
from pathlib import Path

from aise.phases.design import check, render
from aise.phases.design.model import Attribute, Link, Operation, Parameter, Step
from aise.phases.refinement import apply
from aise.phases.refinement.edits import (
    AddAttribute,
    RemoveActor,
    RemoveClass,
    RemoveComponent,
    RemoveNode,
    RenameActor,
    RenameClass,
    RenameComponent,
    UpdateOperation,
)
from aise.store import FileChange, Workspace
from aise.store.requirements import render as render_requirements

from .conftest import AGENT, REQUIREMENTS, model


def test_renaming_a_class_reaches_every_reference(tmp_path: Path) -> None:
    before = model()
    before.classes[0].attributes.append(Attribute(name="subtasks", type="list[Task]"))
    before.sequences[0].steps.append(
        Step(source="TaskService", target="Task", message="Task(title)")
    )

    applied = apply(before, [RenameClass(old="Task", new="TodoItem")])

    after = applied.model
    assert applied.errors == []
    assert [r.target for r in after.relations] == ["TaskRepository", "TodoItem"]
    assert "TodoItem" in after.sequences[1].participants
    assert after.sequences[1].steps[-1].target == "TodoItem"
    assert after.sequences[0].steps[-1].message == "TodoItem(title)"
    assert after.components[1].classes == ["TodoItem", "TaskRepository"]
    assert after.decisions[0].elements == ["class:TodoItem"]
    assert after.classes[0].attributes[-1].type == "list[TodoItem]"
    repository = after.classes[2]
    assert repository.operations[0].parameters[0].type == "TodoItem"
    assert repository.operations[1].returns == "TodoItem"
    assert after.classes[1].name == "TaskService"  # whole words only

    views = render(after)
    for path, text in views.items():
        assert not re.search(r"\bTask\b", text), path
    ws = Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")
    files = {"requirements.md": render_requirements(REQUIREMENTS), **views}
    ws.save([FileChange(path=p, content=c) for p, c in files.items()], AGENT, "design")
    index = ws.trace_index()
    assert index.dangling() == [] and index.issues == []
    assert check(after, REQUIREMENTS) == []


def test_renaming_an_actor_reaches_use_cases_and_sequences() -> None:
    after = apply(model(), [RenameActor(old="User", new="Owner")]).model
    assert [u.actors for u in after.use_cases] == [["Owner"], ["Owner"]]
    assert after.sequences[0].participants[0] == "Owner"
    assert after.sequences[0].steps[0].source == "Owner"
    assert after.sequences[0].steps[-1].target == "Owner"
    assert check(after, REQUIREMENTS) == []


def test_renaming_a_component_reaches_dependencies_nodes_and_decisions() -> None:
    before = model()
    before.decisions[0].elements.append("component:Storage")
    after = apply(before, [RenameComponent(old="Storage", new="Store")]).model
    assert after.components[0].depends_on == ["Store"]
    assert after.nodes[0].hosts == ["TodoCli", "Store"]
    assert after.decisions[0].elements == ["class:Task", "component:Store"]
    assert check(after, REQUIREMENTS) == []


def test_renaming_an_operation_rewrites_the_calls_to_it() -> None:
    renamed = Operation(name="finish", parameters=[Parameter(name="task_id", type="int")])
    after = apply(
        model(), [UpdateOperation(class_name="TaskService", name="complete", operation=renamed)]
    ).model
    assert after.sequences[1].steps[0].message == "finish(task_id)"
    assert after.sequences[1].steps[2].message == "complete()"  # Task.complete is another one
    assert check(after, REQUIREMENTS) == []


def test_changing_one_class_leaves_the_other_views_byte_identical() -> None:
    before = model()
    edit = AddAttribute(class_name="Task", attribute=Attribute(name="priority", type="int"))
    after = apply(before, [edit]).model
    old, new = render(before), render(after)
    changed = sorted(p for p in old if old[p] != new[p])
    assert changed == ["design/class.mmd"]


def test_removing_a_class_drops_relations_and_memberships_but_not_sequence_steps() -> None:
    after = apply(model(), [RemoveClass(name="TaskRepository")]).model
    assert [(r.source, r.target) for r in after.relations] == []
    assert after.components[1].classes == ["Task"]
    assert "TaskRepository" in after.sequences[0].participants  # left for the planner to fix
    rules = {(f.rule, f.element) for f in check(after, REQUIREMENTS)}
    assert ("unknown-reference", "sequence:add-task") in rules


def test_removing_actors_components_and_nodes_cleans_structural_links() -> None:
    m = model()
    m.nodes[0].connects_to = []
    after = apply(m, [RemoveActor(name="User"), RemoveComponent(name="Storage")]).model
    assert [u.actors for u in after.use_cases] == [[], []]
    assert after.components[0].depends_on == []
    assert after.nodes[0].hosts == ["TodoCli"]

    with_link = model()
    with_link.nodes[0].connects_to = []
    with_link.nodes.append(with_link.nodes[0].model_copy(update={"name": "Server", "hosts": []}))
    with_link.nodes[1].connects_to = []
    with_link.nodes[0].connects_to = [Link(node="Server")]
    assert apply(with_link, [RemoveNode(name="Server")]).model.nodes[0].connects_to == []
