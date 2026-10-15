from pathlib import Path

from aise.phases.requirements import Draft, RequirementDraft, assign_ids, highest_used
from aise.store import Author, Workspace
from aise.store.requirements import Requirement, RequirementsDoc

AGENT = Author(kind="agent", name="requirements-agent")


def draft(*items: tuple[str | None, str, str]) -> Draft:
    """(existing_id, title, type)"""
    return Draft(
        requirements=[
            RequirementDraft(existing_id=e, title=t, type=ty, priority="must", acceptance=["ok"])
            for e, t, ty in items
        ]
    )


def previous(*ids: str) -> RequirementsDoc:
    types = {"REQ": "functional", "NFR": "non-functional", "CON": "constraint"}
    return RequirementsDoc(
        project="todo",
        version=3,
        requirements=[
            Requirement.model_validate(
                {"id": i, "title": f"old {i}", "type": types[i[:3]], "priority": "must"}
            )
            for i in ids
        ],
    )


def test_a_first_draft_is_numbered_per_prefix() -> None:
    doc = assign_ids(
        draft(
            (None, "Add", "functional"),
            (None, "Fast", "non-functional"),
            (None, "Done", "functional"),
        ),
        previous=None,
        highest={},
        project="todo",
    )

    assert [r.id for r in doc.requirements] == ["REQ-1", "NFR-1", "REQ-2"]
    assert doc.project == "todo"


def test_existing_ids_are_kept_and_new_ones_continue() -> None:
    doc = assign_ids(
        draft(("REQ-2", "Complete", "functional"), (None, "Due date", "functional")),
        previous=previous("REQ-1", "REQ-2"),
        highest={"REQ": 2},
        project="todo",
    )

    assert [r.id for r in doc.requirements] == ["REQ-2", "REQ-3"]
    assert doc.version == 3


def test_deleted_ids_are_never_reused() -> None:
    doc = assign_ids(
        draft(("REQ-1", "Add", "functional"), (None, "New", "functional")),
        previous=previous("REQ-1"),
        highest={"REQ": 5},  # REQ-2..5 existed once and were deleted
        project="todo",
    )

    assert [r.id for r in doc.requirements] == ["REQ-1", "REQ-6"]


def test_invented_or_duplicated_existing_ids_become_new_ones() -> None:
    doc = assign_ids(
        draft(
            ("REQ-99", "Invented", "functional"),
            ("REQ-1", "Add", "functional"),
            ("REQ-1", "Add again", "functional"),
        ),
        previous=previous("REQ-1"),
        highest={"REQ": 1},
        project="todo",
    )

    assert [r.id for r in doc.requirements] == ["REQ-2", "REQ-1", "REQ-3"]


def test_the_type_decides_the_prefix() -> None:
    doc = assign_ids(
        draft(("REQ-1", "Now a constraint", "constraint"), (None, "Speed", "non-functional")),
        previous=previous("REQ-1"),
        highest={"REQ": 1},
        project="todo",
    )

    assert [r.id for r in doc.requirements] == ["CON-1", "NFR-1"]


def test_open_questions_are_carried_over() -> None:
    d = draft((None, "Add", "functional"))
    d.open_questions = ["Recoverable?"]

    assert assign_ids(d, None, {}, "todo").open_questions == ["Recoverable?"]


def test_highest_used_looks_at_every_version_in_history(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")
    ws.save_requirements(previous("REQ-1", "REQ-2", "REQ-3", "NFR-1"), AGENT, "v1")
    ws.save_requirements(previous("REQ-1"), AGENT, "v2: deleted REQ-2, REQ-3 and NFR-1")

    assert highest_used(ws) == {"REQ": 3, "NFR": 1}


def test_highest_used_of_a_new_project_is_empty(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")

    assert highest_used(ws) == {}
