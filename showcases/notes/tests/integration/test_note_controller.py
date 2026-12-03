from datetime import datetime, timedelta

import pytest

from notes_app.service import note_service as note_service_module
from notes_app.service.note_service import NoteService
from notes_app.storage.note_repository import NoteRepository
from notes_app.ui.note_controller import NoteController


class _DeterministicClock:
    def __init__(self, start: datetime) -> None:
        self._current = start
        self._step = timedelta(seconds=1)

    def now(self) -> datetime:
        value = self._current
        self._current = self._current + self._step
        return value


@pytest.fixture
def clock(monkeypatch):
    clock = _DeterministicClock(datetime(2024, 1, 1, 12, 0, 0))
    monkeypatch.setattr(note_service_module, 'datetime', clock)
    return clock


@pytest.fixture
def repository(tmp_path):
    return NoteRepository(tmp_path / 'notes.json')


@pytest.fixture
def service(repository, clock):
    return NoteService(repository)


@pytest.fixture
def controller(service):
    return NoteController(service)


# @trace -> D-14, D-16, REQ-4, UC-3, sequence:filter-notes-by-tag
def test_clear_filter_restores_full_unfiltered_order(service, controller):
    service.create_note('A', 'Note A', ['home'])
    b = service.create_note('B', 'Note B', ['work'])
    service.create_note('C', 'Note C', ['home'])
    service.pin_note(b.id)

    filtered = controller.show_notes('work')
    unfiltered = controller.show_notes(None)

    assert [note.title for note in filtered] == ['B']
    assert [note.title for note in unfiltered] == ['B', 'C', 'A']


# @trace -> D-15, D-19, REQ-1, UC-1, sequence:create-note
def test_create_note_accepted_shows_note_in_list(controller):
    controller.create_note('Groceries', 'Milk, bread', ['home', 'errands'])

    notes = controller.show_notes(None)

    assert len(notes) == 1
    assert notes[0].title == 'Groceries'
    assert notes[0].text == 'Milk, bread'
    assert notes[0].tags == ['home', 'errands']


# @trace -> D-10, D-15, REQ-2, UC-1, sequence:create-note
def test_create_note_rejected_message_and_count_unchanged(service, controller):
    service.create_note('Existing', 'Existing note', ['home'])

    message = controller.create_note('Idea', 'Something', [])
    notes = controller.show_notes(None)

    assert message != ''
    assert len(notes) == 1
    assert [note.title for note in notes] == ['Existing']


# @trace -> D-15, D-17, REQ-5, UC-4, sequence:delete-note
def test_delete_note_removes_from_list_immediately(service, controller):
    service.create_note('A', 'Note A', ['home'])
    b = service.create_note('B', 'Note B', ['home'])
    service.create_note('C', 'Note C', ['home'])

    controller.delete_note(b.id)
    notes = controller.show_notes(None)
    titles = [note.title for note in notes]

    assert set(titles) == {'A', 'C'}
    assert 'B' not in titles


# @trace -> D-15, D-25, REQ-3, REQ-7, UC-5, sequence:pin-note
def test_pin_note_orders_pinned_first_and_unpin_restores_position(service, controller):
    a = service.create_note('A', 'Note A', ['home'])
    service.create_note('B', 'Note B', ['home'])
    c = service.create_note('C', 'Note C', ['home'])

    controller.pin_note(a.id)
    after_pin_a = controller.show_notes(None)
    assert [note.title for note in after_pin_a] == ['A', 'C', 'B']

    controller.pin_note(c.id)
    after_pin_c = controller.show_notes(None)
    assert [note.title for note in after_pin_c] == ['C', 'A', 'B']

    controller.unpin_note(c.id)
    after_unpin_c = controller.show_notes(None)
    assert [note.title for note in after_unpin_c] == ['A', 'C', 'B']
    assert after_unpin_c[1].title == 'C'
    assert after_unpin_c[1].pinned is False


# @trace -> D-14, REQ-3, REQ-6, UC-2, sequence:list-notes
def test_show_notes_none_returns_full_ordered_list(service, controller):
    service.create_note('A', 'Note A', ['home'])
    service.create_note('B', 'Note B', ['home'])
    service.create_note('C', 'Note C', ['home'])

    notes = controller.show_notes(None)

    assert [note.title for note in notes] == ['C', 'B', 'A']


# @trace -> D-16, REQ-4, UC-3, sequence:filter-notes-by-tag
def test_show_notes_tag_returns_filtered_and_unknown_empty(service, controller):
    service.create_note('Work', 'Note W', ['work'])
    service.create_note('Urgent Work', 'Note U', ['work', 'urgent'])
    service.create_note('Home', 'Note H', ['home'])

    work_notes = controller.show_notes('work')
    private_notes = controller.show_notes('private')

    assert len(work_notes) == 2
    assert {note.title for note in work_notes} == {'Work', 'Urgent Work'}
    assert private_notes == []
