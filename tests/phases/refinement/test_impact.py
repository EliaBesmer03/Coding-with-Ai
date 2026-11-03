from aise.phases.design.model import Attribute
from aise.phases.refinement import apply, impact
from aise.phases.refinement.edits import AddAttribute, AddUseCase, RemoveNode, RenameClass
from aise.workflow import Phase, PhaseState, Status

from .conftest import REQUIREMENTS, model


def states(**approved: bool) -> dict[Phase, PhaseState]:
    result = {phase: PhaseState() for phase in Phase}
    for name in approved:
        result[Phase(name)] = PhaseState(status=Status.APPROVED)
    return result


def test_a_rename_is_reported_as_a_rename_with_every_changed_view() -> None:
    before = model()
    after = apply(before, [RenameClass(old="Task", new="TodoItem")]).model

    result = impact(before, after, REQUIREMENTS, states(requirements=True, design=True, code=True))

    assert result.renamed == [("class:Task", "class:TodoItem")]
    assert "class:Task" not in result.removed and "class:TodoItem" not in result.added
    assert "class:TaskRepository" in result.changed  # its parameter types changed
    assert sorted(result.views) == [
        "design/class.mmd",
        "design/component.mmd",
        "design/sequence-complete-task.mmd",
    ]
    assert result.requirements == ["REQ-1", "REQ-2"]
    assert result.stale_phases == [Phase.CODE]


def test_explicit_renames_win_when_the_element_also_changed() -> None:
    before = model()
    after = apply(
        before,
        [
            RenameClass(old="Task", new="TodoItem"),
            AddAttribute(class_name="TodoItem", attribute=Attribute(name="priority", type="int")),
        ],
    ).model

    guessed = impact(before, after, REQUIREMENTS, states())
    told = impact(before, after, REQUIREMENTS, states(), renames=[("class:Task", "class:TodoItem")])

    assert guessed.renamed == [] and "class:TodoItem" in guessed.added
    assert told.renamed == [("class:Task", "class:TodoItem")]
    assert "class:TodoItem" not in told.added and "class:Task" not in told.removed


def test_added_and_removed_elements_and_their_requirements() -> None:
    before = model()
    after = apply(
        before,
        [
            AddUseCase(name="Delete task", actors=["User"], requirements=["REQ-1"]),
            RemoveNode(name="Laptop"),
        ],
    ).model

    result = impact(before, after, REQUIREMENTS, states(tests=True))

    assert result.added == ["UC-3"]
    assert result.removed == ["node:Laptop"]
    assert result.requirements == ["REQ-1"]
    assert sorted(result.views) == ["design/deployment.mmd", "design/use-case.mmd"]
    assert result.stale_phases == [Phase.TESTS]


def test_no_change_has_no_impact() -> None:
    result = impact(model(), model(), REQUIREMENTS, states(code=True))
    assert result.empty
    assert result.stale_phases == []
    assert result.text() == "No change to the design."


def test_text_lists_everything_for_the_developer() -> None:
    before = model()
    after = apply(before, [RenameClass(old="Task", new="TodoItem")]).model
    text = impact(before, after, REQUIREMENTS, states(code=True)).text()
    assert "Renamed: class:Task → class:TodoItem" in text
    assert "Diagrams: design/class.mmd" in text
    assert "Requirements affected: REQ-1, REQ-2" in text
    assert "Becomes stale on accept: code" in text
