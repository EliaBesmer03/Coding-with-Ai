from pathlib import Path

import pytest

from aise.phases.design import (
    DesignModel,
    DesignModelError,
    assign_design_ids,
    highest_design_ids,
    load_model,
    model_text,
)
from aise.phases.design.model import DESIGN_FILE, Decision, Sequence, UseCase
from aise.store import FileChange, Workspace

from .conftest import AGENT, todo_model


def workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")


def save(ws: Workspace, text: str) -> None:
    ws.save([FileChange(path=DESIGN_FILE, content=text)], AGENT, "design")


def test_model_round_trips_through_design_json(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    model = todo_model()
    save(ws, model_text(model))
    assert load_model(ws) == model


def test_model_text_is_stable(tmp_path: Path) -> None:
    text = model_text(todo_model())
    assert text == model_text(DesignModel.model_validate_json(text))
    assert text.endswith("\n")


def test_without_design_json_there_is_no_model(tmp_path: Path) -> None:
    assert load_model(workspace(tmp_path)) is None


@pytest.mark.parametrize("text", ["{not json", '{"classes": [{"name": 3}]}'])
def test_invalid_design_json_raises_a_readable_error(tmp_path: Path, text: str) -> None:
    ws = workspace(tmp_path)
    save(ws, text)
    with pytest.raises(DesignModelError, match=r"design/design\.json"):
        load_model(ws)


def use_cases(*ids: str) -> DesignModel:
    return DesignModel(
        use_cases=[
            UseCase(id=i, name=f"uc {n}", actors=[], requirements=[]) for n, i in enumerate(ids)
        ]
    )


def test_a_first_design_is_numbered_from_one() -> None:
    model = assign_design_ids(use_cases("new", "x", "UC-9"), None, {})
    assert [u.id for u in model.use_cases] == ["UC-1", "UC-2", "UC-3"]


def test_existing_ids_stay_and_new_ones_continue_above_the_highest_ever_used() -> None:
    previous = use_cases("UC-1", "UC-2")
    model = assign_design_ids(use_cases("UC-2", "new", "UC-1"), previous, {"UC": 5})
    assert [u.id for u in model.use_cases] == ["UC-2", "UC-6", "UC-1"]


def test_invented_or_duplicate_ids_become_new() -> None:
    previous = use_cases("UC-1", "UC-x")
    model = assign_design_ids(use_cases("UC-1", "UC-1", "UC-4"), previous, {"UC": 1})
    assert [u.id for u in model.use_cases] == ["UC-1", "UC-2", "UC-3"]


def test_decisions_are_numbered_like_use_cases() -> None:
    previous = DesignModel(decisions=[Decision(id="D-1", title="a", context="", decision="")])
    draft = DesignModel(
        decisions=[
            Decision(id="", title="b", context="", decision=""),
            Decision(id="D-1", title="a", context="", decision=""),
        ]
    )
    model = assign_design_ids(draft, previous, {"D": 3})
    assert [d.id for d in model.decisions] == ["D-4", "D-1"]


def test_references_follow_renumbered_use_cases() -> None:
    draft = use_cases("login", "UC-7")
    draft.sequences = [
        Sequence(name="log-in", use_case="login", participants=[], steps=[]),
        Sequence(name="other", use_case="UC-7", participants=[], steps=[]),
    ]
    draft.decisions = [
        Decision(id="x", title="t", context="", decision="", elements=["login", "class:A"])
    ]
    model = assign_design_ids(draft, None, {})
    assert [s.use_case for s in model.sequences] == ["UC-1", "UC-2"]
    assert model.decisions[0].elements == ["UC-1", "class:A"]


def test_highest_ids_come_from_every_version_of_design_json(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    old = todo_model()
    old.use_cases.append(UseCase(id="UC-8", name="gone", actors=[], requirements=[]))
    save(ws, model_text(old))
    save(ws, model_text(todo_model()))
    assert highest_design_ids(ws) == {"UC": 8, "D": 1}
