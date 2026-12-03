"""The Note entity shared by storage, service and presentation."""

from __future__ import annotations

from datetime import datetime


# @trace -> class:Note, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7
class Note:
    """A single note: title, text, one or more tags, creation time and identity.

    ``id`` and ``sequence`` are assigned exactly once by ``NoteRepository.add``
    when the note is stored; the entity itself offers no operation to change
    them. Before persistence both carry the documented default ``0`` and the
    creation sequence ``0`` is not a valid stored sequence. The ``pinned`` flag
    defaults to false for a newly created note and is persisted with the note.
    """

    id: int
    title: str
    text: str
    tags: list[str]
    created_at: datetime
    sequence: int
    pinned: bool

    # @trace -> class:Note, UC-1, REQ-1, REQ-2, REQ-6
    def __init__(
        self,
        title: str,
        text: str,
        tags: list[str],
        created_at: datetime,
        pinned: bool,
    ) -> None:
        """Build a not-yet-persisted note with the given content and creation time.

        ``id`` and ``sequence`` start at the pre-persistence default ``0`` and
        are replaced by the repository when the note is added. ``pinned`` is
        supplied by the caller and defaults to false for a new note.
        """
        self.id = 0
        self.title = title
        self.text = text
        self.tags = tags
        self.created_at = created_at
        self.sequence = 0
        self.pinned = pinned

    def __repr__(self) -> str:
        return (
            f"Note(id={self.id!r}, title={self.title!r}, text={self.text!r}, "
            f"tags={self.tags!r}, created_at={self.created_at!r}, "
            f"sequence={self.sequence!r}, pinned={self.pinned!r})"
        )
