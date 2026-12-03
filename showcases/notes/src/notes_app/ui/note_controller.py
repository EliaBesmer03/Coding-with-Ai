from __future__ import annotations

from notes_app.domain.note import Note
from notes_app.service.note_service import NoteService


# @trace -> class:NoteController, UC-1, REQ-1, REQ-2, REQ-6, CON-1
# @trace -> class:NoteController, UC-2, REQ-3, REQ-6, CON-1
# @trace -> class:NoteController, UC-3, REQ-4, REQ-3, CON-1
# @trace -> class:NoteController, UC-4, REQ-5, REQ-6, CON-1
# @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
class NoteController:
    def __init__(self, service: NoteService) -> None:
        self.__service = service

    # @trace -> class:NoteController, UC-2, REQ-3, REQ-6, CON-1
    # @trace -> class:NoteController, UC-3, REQ-4, REQ-3, CON-1
    # @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    # @trace -> REQ-1, REQ-2, REQ-5, UC-1, UC-4
    def show_notes(self, tag: str | None) -> list[Note]:
        if tag is None or tag == '':
            return self.__service.list_notes()
        return self.__service.list_notes_by_tag(tag)

    # @trace -> class:NoteController, UC-1, REQ-1, REQ-2, REQ-6, CON-1
    # @trace -> REQ-3, REQ-4, REQ-5, UC-2, UC-3, UC-4
    # @trace -> REQ-7, UC-5
    def create_note(self, title: str, text: str, tags: list[str]) -> str:
        try:
            self.__service.create_note(title, text, tags)
        except ValueError as error:
            message = str(error).strip()
            return message or 'At least one tag is required.'
        self.__service.list_notes()
        return ''

    # @trace -> class:NoteController, UC-4, REQ-5, REQ-6, CON-1
    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3
    # @trace -> REQ-7, UC-5
    def delete_note(self, note_id: int) -> None:
        self.__service.delete_note(note_id)
        self.__service.list_notes()

    # @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    # @trace -> REQ-1, REQ-2, REQ-5, UC-1, UC-2, UC-3, UC-4
    def pin_note(self, note_id: int) -> str:
        self.__service.pin_note(note_id)
        self.__service.list_notes()
        return ''

    # @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    # @trace -> REQ-1, REQ-2, REQ-5, UC-1, UC-2, UC-3, UC-4
    def unpin_note(self, note_id: int) -> str:
        self.__service.unpin_note(note_id)
        self.__service.list_notes()
        return ''
