"""JSON-file-backed implementation of the note repository.

The note list is persisted as a single JSON document on disk so that notes
survive a page reload and an application restart. Every public operation is
synchronised with a lock and reads/writes the file itself, so the repository
can safely be used from the worker threads of the web server.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from notes_app.domain.note import Note


# @trace -> class:NoteRepository, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7
class NoteRepository:
    """File-backed store for notes.

    Notes are aggregated by the repository and written to a JSON file. On
    ``add`` the repository assigns the note identifier and a monotonic
    creation sequence, persists the note and returns it to the caller.
    """

    stores: list[Note]
    __storage_path: str
    __lock: threading.Lock

    def __init__(self, storage_path: str) -> None:
        """Create a repository persisting its notes at ``storage_path``.

        No file is read or written here; the storage file is only touched when
        an operation is executed.
        """
        self.__storage_path = storage_path
        self.stores = []
        self.__lock = threading.Lock()

    # @trace -> class:NoteRepository, UC-1, REQ-1, REQ-2, REQ-6
    def add(self, note: Note) -> Note:
        """Assign id and creation sequence to ``note``, persist it and return it.

        The note is constructed by the caller without an identifier; before
        persistence ``Note.id`` and ``Note.sequence`` carry the pre-persistence
        default ``0`` and are overwritten with the persisted values here.
        """
        with self.__lock:
            notes = self.__read_notes()
            next_id = 1
            next_sequence = 1
            for stored in notes:
                if stored.id >= next_id:
                    next_id = stored.id + 1
                if stored.sequence >= next_sequence:
                    next_sequence = stored.sequence + 1
            note.id = next_id
            note.sequence = next_sequence
            notes.append(note)
            self.__write_notes(notes)
            self.stores = list(notes)
            return note

    # @trace -> class:NoteRepository, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7
    def list_all(self) -> list[Note]:
        """Return every stored note as read from the storage file."""
        with self.__lock:
            notes = self.__read_notes()
            self.stores = list(notes)
            return notes

    # @trace -> class:NoteRepository, UC-3, UC-5, REQ-3, REQ-4, REQ-6, REQ-7
    def list_by_tag(self, tag: str) -> list[Note]:
        """Return the stored notes carrying exactly the tag string ``tag``."""
        with self.__lock:
            notes = self.__read_notes()
            self.stores = list(notes)
            return [note for note in notes if tag in note.tags]

    # @trace -> class:NoteRepository, UC-4, REQ-5, REQ-6, REQ-7
    def delete(self, note_id: int) -> None:
        """Remove the note with ``note_id`` from the storage file on disk."""
        with self.__lock:
            notes = self.__read_notes()
            remaining = [note for note in notes if note.id != note_id]
            if len(remaining) != len(notes):
                self.__write_notes(remaining)
            self.stores = list(remaining)

    # @trace -> class:NoteRepository, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
    def set_pinned(self, note_id: int, pinned: bool) -> Note:
        """Set the pinned flag, persist it and return the updated note."""
        with self.__lock:
            notes = self.__read_notes()
            updated: Note | None = None
            for note in notes:
                if note.id == note_id:
                    note.pinned = pinned
                    updated = note
                    break
            if updated is None:
                raise ValueError("note not found")
            self.__write_notes(notes)
            self.stores = list(notes)
            return updated

    def __read_notes(self) -> list[Note]:
        """Load the persisted notes from the storage file."""
        path = Path(self.__storage_path)
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        if not raw.strip():
            return []
        data = json.loads(raw)
        notes: list[Note] = []
        for item in data.get("notes", []):
            note = Note(
                str(item["title"]),
                str(item["text"]),
                [str(tag) for tag in item["tags"]],
                self.__parse_created_at(item["created_at"]),
                bool(item.get("pinned", False)),
            )
            note.id = int(item["id"])
            note.sequence = int(item["sequence"])
            notes.append(note)
        return notes

    def __write_notes(self, notes: list[Note]) -> None:
        """Persist ``notes`` atomically to the storage file."""
        path = Path(self.__storage_path)
        parent = path.parent
        parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "notes": [
                {
                    "id": note.id,
                    "sequence": note.sequence,
                    "title": note.title,
                    "text": note.text,
                    "tags": list(note.tags),
                    "created_at": self.__format_created_at(note.created_at),
                    "pinned": bool(note.pinned),
                }
                for note in notes
            ]
        }
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        handle, temporary_path = tempfile.mkstemp(
            dir=str(parent), prefix=path.name, suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, str(path))
        except BaseException:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)
            raise

    def __format_created_at(self, created_at: datetime) -> str:
        """Serialize the creation time of a note."""
        return created_at.isoformat()

    def __parse_created_at(self, value: str) -> datetime:
        """Deserialize the persisted creation time of a note."""
        return datetime.fromisoformat(str(value))
