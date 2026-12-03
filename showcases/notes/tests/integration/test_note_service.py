"""Integration tests for NoteService over the file-backed NoteRepository."""

from datetime import datetime

import pytest

from notes_app.service.note_service import NoteService
from notes_app.storage.note_repository import NoteRepository


FIXED_CREATED_AT = datetime(2024, 5, 1, 10, 0, 0)


class FixedDateTime(datetime):
    """Deterministic replacement for the datetime class used by NoteService."""

    @classmethod
    def now(cls, tz=None):
        return FIXED_CREATED_AT


@pytest.fixture
def fixed_clock(monkeypatch):
    """Install a deterministic clock into the product service module."""
    monkeypatch.setattr("notes_app.service.note_service.datetime", FixedDateTime)
    return FIXED_CREATED_AT


# @trace -> D-10, D-7, REQ-1, UC-1, sequence:create-note
def test_create_note_accepts_single_and_multiple_tags_unchanged(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    single = service.create_note("Single tag", "One tag body", ["work"])
    multiple = service.create_note("Three tags", "Three tag body", ["a", "b", "c"])
    stored = service.list_notes()

    assert single.tags == ["work"]
    assert multiple.tags == ["a", "b", "c"]
    assert len(stored) == 2
    stored_single = [note for note in stored if note.title == "Single tag"][0]
    stored_multiple = [note for note in stored if note.title == "Three tags"][0]
    assert stored_single.tags == ["work"]
    assert stored_multiple.tags == ["a", "b", "c"]


# @trace -> D-12, REQ-2, UC-1, sequence:create-note
def test_create_note_empty_tags_raises_and_stores_nothing(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    with pytest.raises(ValueError, match="at least one tag is required"):
        service.create_note("Idea", "Something", [])
    stored = service.list_notes()

    assert stored == []
    assert "Idea" not in [note.title for note in stored]


# @trace -> D-10, D-15, REQ-1, UC-1, sequence:create-note
def test_create_note_increments_note_count_one_per_success(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("First", "Body one", ["tag"])
    service.create_note("Second", "Body two", ["tag"])
    service.create_note("Third", "Body three", ["tag"])
    stored = service.list_notes()

    assert len(stored) == 3
    assert [note.title for note in stored] == ["Third", "Second", "First"]


# @trace -> D-13, D-18, D-7, REQ-1, UC-1, sequence:create-note
def test_create_note_stores_title_text_and_tags_unchanged(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("Groceries", "Milk, bread", ["home", "errands"])
    reloaded_service = NoteService(NoteRepository(storage_path))
    stored = reloaded_service.list_notes()

    assert len(stored) == 1
    reloaded = stored[0]
    assert reloaded.title == "Groceries"
    assert reloaded.text == "Milk, bread"
    assert reloaded.tags == ["home", "errands"]


# @trace -> D-17, D-18, REQ-5, UC-4, sequence:delete-note
def test_delete_last_note_leaves_empty_list_and_new_service_sees_empty(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    created = service.create_note("Only note", "Body", ["work"])
    service.delete_note(created.id)
    reloaded_service = NoteService(NoteRepository(storage_path))
    stored = reloaded_service.list_notes()

    assert stored == []
    assert [note.title for note in stored] == []


# @trace -> D-15, D-17, REQ-5, UC-4, sequence:delete-note
def test_delete_note_removes_note_from_list(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("A", "Body A", ["tag"])
    note_b = service.create_note("B", "Body B", ["tag"])
    service.create_note("C", "Body C", ["tag"])
    service.delete_note(note_b.id)
    stored = service.list_notes()

    assert len(stored) == 2
    assert {note.title for note in stored} == {"A", "C"}
    assert "B" not in [note.title for note in stored]


# @trace -> D-17, D-25, REQ-5, REQ-7, UC-4, UC-5, sequence:delete-note
def test_delete_pinned_note_absent_after_reload_and_restart(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    created = service.create_note("Pinned", "Body", ["work"])
    service.pin_note(created.id)
    service.delete_note(created.id)
    reloaded_one = NoteService(NoteRepository(storage_path))
    first_reload = reloaded_one.list_notes()
    reloaded_two = NoteService(NoteRepository(storage_path))
    second_reload = reloaded_two.list_notes()

    assert first_reload == []
    assert second_reload == []


# @trace -> D-14, D-8, REQ-4, UC-3, sequence:filter-notes-by-tag
def test_list_notes_by_tag_filters_exact_and_keeps_order(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("Work only", "Body", ["work"])
    service.create_note("Work urgent", "Body", ["work", "urgent"])
    service.create_note("Home", "Body", ["home"])
    matches = service.list_notes_by_tag("work")

    assert [note.title for note in matches] == ["Work urgent", "Work only"]
    assert matches[0].tags == ["work", "urgent"]
    assert matches[1].tags == ["work"]


# @trace -> D-25, REQ-4, REQ-7, UC-3, UC-5, sequence:filter-notes-by-tag
def test_list_notes_by_tag_pinned_first(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    work = service.create_note("Work only", "Body", ["work"])
    service.create_note("Work urgent", "Body", ["work", "urgent"])
    service.create_note("Home", "Body", ["home"])
    service.pin_note(work.id)
    matches = service.list_notes_by_tag("work")

    assert len(matches) == 2
    assert [note.title for note in matches] == ["Work only", "Work urgent"]
    assert [note.pinned for note in matches] == [True, False]
    assert "Home" not in [note.title for note in matches]


# @trace -> D-16, REQ-4, UC-3, sequence:filter-notes-by-tag
def test_list_notes_by_tag_unknown_returns_empty(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("Work", "Body", ["work"])
    service.create_note("Home", "Body", ["home"])
    matches = service.list_notes_by_tag("private")

    assert matches == []
    assert len(matches) == 0


# @trace -> D-25, D-8, REQ-3, REQ-7, UC-2, UC-5, sequence:list-notes
def test_list_notes_multiple_pinned_newest_first(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    note_a = service.create_note("A", "Body A", ["tag"])
    service.create_note("B", "Body B", ["tag"])
    note_c = service.create_note("C", "Body C", ["tag"])
    service.pin_note(note_a.id)
    service.pin_note(note_c.id)
    stored = service.list_notes()

    assert [note.title for note in stored] == ["C", "A", "B"]


# @trace -> D-13, D-14, D-8, REQ-3, UC-2, sequence:list-notes
def test_list_notes_orders_newest_first_with_same_second_sequence_tiebreak(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("A", "Body A", ["tag"])
    service.create_note("B", "Body B", ["tag"])
    service.create_note("C", "Body C", ["tag"])
    stored = service.list_notes()

    assert [note.title for note in stored] == ["C", "B", "A"]


# @trace -> D-25, D-8, REQ-3, REQ-7, UC-2, UC-5, sequence:list-notes
def test_list_notes_pinned_first(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    service.create_note("A", "Body A", ["tag"])
    note_b = service.create_note("B", "Body B", ["tag"])
    service.create_note("C", "Body C", ["tag"])
    service.pin_note(note_b.id)
    stored = service.list_notes()

    assert [note.title for note in stored] == ["B", "C", "A"]


# @trace -> D-14, REQ-3, UC-2, sequence:list-notes
def test_list_notes_returns_each_stored_note_exactly_once(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    note_a = service.create_note("Alpha", "Body", ["tag"])
    note_b = service.create_note("Beta", "Body", ["tag"])
    note_c = service.create_note("Gamma", "Body", ["tag"])
    note_d = service.create_note("Delta", "Body", ["tag"])
    service.pin_note(note_b.id)
    service.pin_note(note_d.id)
    stored = service.list_notes()

    assert len(stored) == 4
    assert {note.id for note in stored} == {note_a.id, note_b.id, note_c.id, note_d.id}
    assert len({note.id for note in stored}) == 4


# @trace -> D-18, D-25, REQ-6, REQ-7, UC-5, sequence:pin-note
def test_pin_note_persists_across_repository_reload_and_service_restart(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    pinned = service.create_note("Pinned", "Body", ["work"])
    service.pin_note(pinned.id)
    service.create_note("Unpinned", "Body", ["work"])
    reloaded_one = NoteService(NoteRepository(storage_path))
    first_reload = reloaded_one.list_notes()
    reloaded_two = NoteService(NoteRepository(storage_path))
    second_reload = reloaded_two.list_notes()

    assert [note.title for note in first_reload] == ["Pinned", "Unpinned"]
    assert [note.pinned for note in first_reload] == [True, False]
    assert [note.title for note in second_reload] == ["Pinned", "Unpinned"]
    assert [note.pinned for note in second_reload] == [True, False]


# @trace -> D-25, D-8, REQ-3, REQ-7, UC-2, UC-5, sequence:list-notes
def test_pinned_same_second_tiebreak_wxyz(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    note_w = service.create_note("W", "Body W", ["tag"])
    note_x = service.create_note("X", "Body X", ["tag"])
    service.create_note("Y", "Body Y", ["tag"])
    note_z = service.create_note("Z", "Body Z", ["tag"])
    service.pin_note(note_w.id)
    service.pin_note(note_x.id)
    service.pin_note(note_z.id)
    stored = service.list_notes()

    assert [note.title for note in stored] == ["Z", "X", "W", "Y"]


# @trace -> D-25, REQ-7, UC-5, sequence:pin-note
def test_unpin_note_returns_to_unpinned_position(tmp_path, fixed_clock):
    storage_path = str(tmp_path / "notes.json")
    service = NoteService(NoteRepository(storage_path))

    note_a = service.create_note("A", "Body A", ["tag"])
    service.create_note("B", "Body B", ["tag"])
    note_c = service.create_note("C", "Body C", ["tag"])
    service.pin_note(note_a.id)
    service.pin_note(note_c.id)
    service.unpin_note(note_c.id)
    stored = service.list_notes()

    assert [note.title for note in stored] == ["A", "C", "B"]
    assert [note.pinned for note in stored] == [True, False, False]
