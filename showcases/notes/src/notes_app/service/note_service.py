"""Application service for notes."""

from datetime import datetime

from notes_app.domain.note import Note
from notes_app.storage.note_repository import NoteRepository


# @trace -> class:NoteService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1
class NoteService:
    """Application logic for creating, listing, filtering, pinning and deleting notes."""

    # @trace -> class:NoteService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1
    def __init__(self, repository: NoteRepository) -> None:
        self.__repository: NoteRepository = repository

    # @trace -> class:NoteService, UC-1, REQ-1, REQ-2, REQ-6, CON-1
    def create_note(self, title: str, text: str, tags: list[str]) -> Note:
        """Create and persist a note after validating that at least one tag exists."""
        if not tags:
            raise ValueError("at least one tag is required")

        created_at = datetime.now()
        note = Note(title, text, list(tags), created_at, pinned=False)
        return self.__repository.add(note)

    # @trace -> class:NoteService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1
    def list_notes(self) -> list[Note]:
        """Return every note with pinned notes first and newest first in each group."""
        notes = self.__repository.list_all()
        return sorted(
            notes,
            key=lambda note: (note.pinned, note.created_at, note.sequence),
            reverse=True,
        )

    # @trace -> class:NoteService, UC-3, UC-5, REQ-3, REQ-4, REQ-6, REQ-7, CON-1
    def list_notes_by_tag(self, tag: str) -> list[Note]:
        """Return notes carrying exactly the given tag, pinned first and newest first."""
        notes = self.__repository.list_by_tag(tag)
        return sorted(
            notes,
            key=lambda note: (note.pinned, note.created_at, note.sequence),
            reverse=True,
        )

    # @trace -> class:NoteService, UC-4, REQ-5, REQ-6, CON-1
    # @trace -> REQ-7
    def delete_note(self, note_id: int) -> None:
        """Delete the note with the given identifier from persistent storage."""
        self.__repository.delete(note_id)

    # @trace -> class:NoteService, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    def pin_note(self, note_id: int) -> None:
        """Mark the note with the given identifier as pinned."""
        self.__repository.set_pinned(note_id, True)

    # @trace -> class:NoteService, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    def unpin_note(self, note_id: int) -> None:
        """Clear the pinned flag of the note with the given identifier."""
        self.__repository.set_pinned(note_id, False)
