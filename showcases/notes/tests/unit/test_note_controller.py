"""Unit tests for NoteController driven through a recording fake NoteService."""

from __future__ import annotations

from notes_app.ui.note_controller import NoteController


class StubNote:
    """Minimal stand-in for a stored note returned by the recording service."""

    def __init__(self, title: str) -> None:
        self.title = title


class RecordingNoteService:
    """Recording fake of NoteService exposing only the operations NoteController uses."""

    def __init__(self, notes: list[StubNote]) -> None:
        self.notes = list(notes)
        self.calls: list[tuple] = []
        self.create_error: ValueError | None = None
        self.notes_after_delete: list[StubNote] | None = None
        self.notes_after_pin: list[StubNote] | None = None
        self.notes_after_unpin: list[StubNote] | None = None

    def create_note(self, title: str, text: str, tags: list[str]) -> StubNote:
        self.calls.append(("create_note", title, text, list(tags)))
        if self.create_error is not None:
            raise self.create_error
        return StubNote(title)

    def list_notes(self) -> list[StubNote]:
        self.calls.append(("list_notes",))
        return list(self.notes)

    def list_notes_by_tag(self, tag: str) -> list[StubNote]:
        self.calls.append(("list_notes_by_tag", tag))
        return list(self.notes)

    def delete_note(self, note_id: int) -> None:
        self.calls.append(("delete_note", note_id))
        if self.notes_after_delete is not None:
            self.notes = list(self.notes_after_delete)

    def pin_note(self, note_id: int) -> StubNote | None:
        self.calls.append(("pin_note", note_id))
        if self.notes_after_pin is not None:
            self.notes = list(self.notes_after_pin)
        return None

    def unpin_note(self, note_id: int) -> StubNote | None:
        self.calls.append(("unpin_note", note_id))
        if self.notes_after_unpin is not None:
            self.notes = list(self.notes_after_unpin)
        return None


def test_create_note_returns_validation_message_and_leaves_list_unchanged():
    # @trace -> D-10, D-22, REQ-2, UC-1, sequence:create-note
    # Arrange: the fake service rejects the empty tag list and still holds one existing note.
    service = RecordingNoteService([StubNote("Existing")])
    service.create_error = ValueError("at least one tag is required")
    controller = NoteController(service)

    # Act: submit a note without any tag.
    message = controller.create_note("Idea", "Something", [])

    # Assert: the controller turns the rejected submission into the validation message text.
    assert message == "at least one tag is required"
    assert service.calls[0] == ("create_note", "Idea", "Something", [])
    # Assert: the note list is unchanged, so no note titled "Idea" is stored.
    refreshed = controller.show_notes(None)
    assert [note.title for note in refreshed] == ["Existing"]


def test_delete_note_delegates_and_refreshes_list():
    # @trace -> D-15, D-17, D-24, REQ-5, UC-4, sequence:delete-note
    # Arrange: deleting note 2 leaves notes A and C in the service.
    service = RecordingNoteService([StubNote("A"), StubNote("B"), StubNote("C")])
    service.notes_after_delete = [StubNote("A"), StubNote("C")]
    controller = NoteController(service)

    # Act: delete note B (id 2) directly, with no confirmation step.
    controller.delete_note(2)

    # Assert: the controller delegates the deletion and then queries the service once for the fresh list.
    assert service.calls == [("delete_note", 2), ("list_notes",)]
    # Assert: the refreshed list shown by the controller contains notes A and C only.
    refreshed = controller.show_notes(None)
    assert [note.title for note in refreshed] == ["A", "C"]


def test_pin_and_unpin_delegate_and_refresh_list():
    # @trace -> D-15, D-24, D-25, REQ-7, UC-5, sequence:pin-note
    # Arrange: pinning note 2 lifts it to the top; unpinning returns the newest-first ordering.
    service = RecordingNoteService([StubNote("C"), StubNote("B"), StubNote("A")])
    service.notes_after_pin = [StubNote("B"), StubNote("A")]
    service.notes_after_unpin = [StubNote("B"), StubNote("C"), StubNote("A")]
    controller = NoteController(service)

    # Act: pin note 2 directly, with no confirmation step.
    controller.pin_note(2)

    # Assert: pin delegates and then queries the freshly ordered list once.
    assert service.calls == [("pin_note", 2), ("list_notes",)]
    pinned_order = controller.show_notes(None)
    assert [note.title for note in pinned_order] == ["B", "A"]

    # Act: unpin the same note directly, with no confirmation step.
    service.calls.clear()
    controller.unpin_note(2)

    # Assert: unpin delegates and then queries the freshly ordered list once.
    assert service.calls == [("unpin_note", 2), ("list_notes",)]
    unpinned_order = controller.show_notes(None)
    assert [note.title for note in unpinned_order] == ["B", "C", "A"]
