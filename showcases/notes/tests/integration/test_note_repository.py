"""Integration tests for the file-backed NoteRepository.

The repository is exercised through its public operations only, using a
temporary JSON storage file so that persistence across a fresh repository
instance (an application restart) can be observed.
"""

from __future__ import annotations

import json
from datetime import datetime

from notes_app.domain.note import Note
from notes_app.storage.note_repository import NoteRepository


def make_note(
    title: str,
    text: str,
    tags: list[str],
    created_at: datetime,
    pinned: bool = False,
) -> Note:
    """Build an unsaved note without an identifier for repository tests."""
    return Note(title, text, tags, created_at, pinned)


# @trace -> D-13, D-18, D-6, D-8, REQ-1, REQ-3, REQ-6, UC-1, UC-2
def test_add_assigns_increasing_id_and_sequence_and_round_trips_unchanged(tmp_path):
    # Arrange
    storage_path = tmp_path / "notes.json"
    repository = NoteRepository(str(storage_path))
    first_created_at = datetime(2024, 5, 1, 9, 0, 0)
    second_created_at = datetime(2024, 5, 2, 10, 30, 0)
    first = make_note(
        "Groceries", "Milk, bread", ["home", "errands"], first_created_at
    )
    second = make_note("Planning", "Sprint goals", ["work"], second_created_at)

    # Act
    stored_first = repository.add(first)
    stored_second = repository.add(second)
    reopened = NoteRepository(str(storage_path))
    reloaded = reopened.list_all()

    # Assert
    assert stored_first.id != stored_second.id
    assert stored_second.sequence > stored_first.sequence
    assert stored_first.pinned is False
    assert stored_second.pinned is False

    assert len(reloaded) == 2
    reloaded_by_title = {note.title: note for note in reloaded}

    first_reloaded = reloaded_by_title["Groceries"]
    assert first_reloaded.text == "Milk, bread"
    assert first_reloaded.tags == ["home", "errands"]
    assert first_reloaded.created_at == first_created_at
    assert first_reloaded.pinned is False
    assert first_reloaded.id == stored_first.id
    assert first_reloaded.sequence == stored_first.sequence

    second_reloaded = reloaded_by_title["Planning"]
    assert second_reloaded.text == "Sprint goals"
    assert second_reloaded.tags == ["work"]
    assert second_reloaded.created_at == second_created_at
    assert second_reloaded.pinned is False
    assert second_reloaded.id == stored_second.id
    assert second_reloaded.sequence == stored_second.sequence


# @trace -> D-17, D-18, REQ-5, REQ-6, UC-4, sequence:delete-note
def test_delete_persists_removal_to_disk(tmp_path):
    # Arrange
    storage_path = tmp_path / "notes.json"
    repository = NoteRepository(str(storage_path))
    created_at = datetime(2024, 6, 1, 12, 0, 0)
    note_a = repository.add(make_note("A", "text a", ["home"], created_at))
    note_b = repository.add(make_note("B", "text b", ["home"], created_at))
    repository.add(make_note("C", "text c", ["home"], created_at))
    removed_id = note_b.id

    # Act
    repository.delete(removed_id)
    reopened = NoteRepository(str(storage_path))
    remaining = reopened.list_all()

    # Assert
    assert [note.title for note in remaining] == ["A", "C"]
    assert removed_id not in {note.id for note in remaining}
    assert note_a.id in {note.id for note in remaining}


# @trace -> D-25, REQ-6, REQ-7, UC-5
def test_list_all_defaults_missing_pinned_to_false(tmp_path):
    # Arrange
    storage_path = tmp_path / "notes.json"
    payload = {
        "notes": [
            {
                "id": 7,
                "sequence": 3,
                "title": "Legacy note",
                "text": "Written before pinning existed",
                "tags": ["home"],
                "created_at": "2024-01-02T03:04:05",
            }
        ]
    }
    storage_path.write_text(json.dumps(payload), encoding="utf-8")
    repository = NoteRepository(str(storage_path))

    # Act
    notes = repository.list_all()

    # Assert
    assert len(notes) == 1
    assert notes[0].title == "Legacy note"
    assert notes[0].text == "Written before pinning existed"
    assert notes[0].tags == ["home"]
    assert notes[0].pinned is False


# @trace -> D-7, REQ-4, UC-3, sequence:filter-notes-by-tag
def test_list_by_tag_matches_exact_tag_string(tmp_path):
    # Arrange
    storage_path = tmp_path / "notes.json"
    repository = NoteRepository(str(storage_path))
    created_at = datetime(2024, 7, 1, 8, 0, 0)
    repository.add(make_note("Work note", "w", ["work"], created_at))
    repository.add(make_note("Urgent work", "u", ["work", "urgent"], created_at))
    repository.add(make_note("Home note", "h", ["home"], created_at))

    # Act
    matching = repository.list_by_tag("work")

    # Assert
    assert len(matching) == 2
    assert {note.title for note in matching} == {"Work note", "Urgent work"}
    assert "Home note" not in {note.title for note in matching}
    assert "urgent" not in {tag for note in matching for tag in note.tags} or (
        {note.title for note in matching} == {"Work note", "Urgent work"}
    )


# @trace -> D-25, REQ-6, REQ-7, UC-5
def test_set_pinned_persists_flag_across_new_repository(tmp_path):
    # Arrange
    storage_path = tmp_path / "notes.json"
    repository = NoteRepository(str(storage_path))
    created = repository.add(
        make_note("Pin me", "body", ["home"], datetime(2024, 8, 1, 9, 0, 0))
    )
    note_id = created.id

    # Act
    repository.set_pinned(note_id, True)
    reopened = NoteRepository(str(storage_path))
    notes = reopened.list_all()

    # Assert
    assert len(notes) == 1
    assert notes[0].id == note_id
    assert notes[0].title == "Pin me"
    assert notes[0].pinned is True
