'''Unit tests for note service validation and ordering.'''

from datetime import datetime

import pytest

import notes_app.service.note_service as note_service_module
from notes_app.domain.note import Note
from notes_app.service.note_service import NoteService


class _FixedDateTime:
    @classmethod
    def now(cls) -> datetime:
        return datetime(2024, 5, 1, 10, 0, 0)


class FakeNoteRepository:
    '''Small recording repository used by the service unit tests.'''

    def __init__(self, notes=None, by_tag=None):
        self.notes = list(notes or [])
        self.by_tag = dict(by_tag or {})
        self.add_calls = []
        self.list_by_tag_calls = []
        self.list_all_calls = 0

    def add(self, note):
        self.add_calls.append(note)
        self.notes.append(note)
        return note

    def list_all(self):
        self.list_all_calls += 1
        return list(self.notes)

    def list_by_tag(self, tag):
        self.list_by_tag_calls.append(tag)
        if tag in self.by_tag:
            return list(self.by_tag[tag])
        return [note for note in self.notes if tag in note.tags]


def _make_note(title, created_at, pinned, sequence):
    note = Note(title, 'text', ['work'], created_at, pinned=pinned)
    note.sequence = sequence
    return note


# @trace -> D-12, D-22, REQ-2, UC-1, sequence:create-note
def test_create_note_rejects_empty_tags_before_persistence(monkeypatch):
    # Arrange
    monkeypatch.setattr(note_service_module, 'datetime', _FixedDateTime)
    repository = FakeNoteRepository()
    service = NoteService(repository)

    # Act
    with pytest.raises(ValueError) as exc_info:
        service.create_note('Idea', 'Something', [])

    # Assert
    assert str(exc_info.value) == 'at least one tag is required'
    assert repository.add_calls == []
    assert repository.notes == []


# @trace -> D-14, D-25, REQ-4, REQ-7, UC-3, UC-5, sequence:filter-notes-by-tag
def test_list_notes_by_tag_sorts_pinned_first_then_newest_first():
    # Arrange
    older_pinned = _make_note(
        'Older pinned', datetime(2024, 5, 1, 9, 0, 0), True, 1
    )
    newer_unpinned = _make_note(
        'Newer unpinned', datetime(2024, 5, 1, 10, 0, 0), False, 2
    )
    newer_pinned_low = _make_note(
        'Newer pinned low', datetime(2024, 5, 1, 10, 0, 0), True, 3
    )
    newer_pinned_high = _make_note(
        'Newer pinned high', datetime(2024, 5, 1, 10, 0, 0), True, 4
    )
    repository = FakeNoteRepository(
        by_tag={
            'work': [
                older_pinned,
                newer_unpinned,
                newer_pinned_low,
                newer_pinned_high,
            ]
        }
    )
    service = NoteService(repository)

    # Act
    notes = service.list_notes_by_tag('work')

    # Assert
    assert [note.title for note in notes] == [
        'Newer pinned high',
        'Newer pinned low',
        'Older pinned',
        'Newer unpinned',
    ]
    assert repository.list_by_tag_calls == ['work']


# @trace -> D-14, D-25, D-8, REQ-3, REQ-7, UC-2, UC-5, sequence:list-notes
def test_list_notes_sorts_pinned_first_then_newest_first():
    # Arrange
    pinned_older_same_second = _make_note(
        'Pinned older same second', datetime(2024, 5, 1, 10, 0, 0), True, 1
    )
    unpinned_same_second = _make_note(
        'Unpinned same second', datetime(2024, 5, 1, 10, 0, 0), False, 3
    )
    pinned_newer_same_second = _make_note(
        'Pinned newer same second', datetime(2024, 5, 1, 10, 0, 0), True, 2
    )
    unpinned_older = _make_note(
        'Unpinned older', datetime(2024, 5, 1, 9, 0, 0), False, 4
    )
    repository = FakeNoteRepository(
        notes=[
            pinned_older_same_second,
            unpinned_same_second,
            pinned_newer_same_second,
            unpinned_older,
        ]
    )
    service = NoteService(repository)

    # Act
    notes = service.list_notes()

    # Assert
    assert [note.title for note in notes] == [
        'Pinned newer same second',
        'Pinned older same second',
        'Unpinned same second',
        'Unpinned older',
    ]
    assert repository.list_all_calls == 1
