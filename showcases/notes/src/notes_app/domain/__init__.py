"""Domain package holding the shared Note entity."""

# @trace -> component:NotesDomain

from notes_app.domain.note import Note

__all__: list[str] = ["Note"]
