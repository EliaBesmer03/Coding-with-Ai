from datetime import datetime

from notes_app.domain.note import Note


# @trace -> D-25, D-6, D-7, REQ-1, REQ-3, REQ-7, UC-1, UC-5
def test_note_holds_fields_and_pinned_false():
    # Arrange
    created_at = datetime(2024, 5, 1, 10, 0, 0)
    tags = ["home", "errands"]

    # Act
    note = Note(
        title="Groceries",
        text="Milk, bread",
        tags=tags,
        created_at=created_at,
        pinned=False,
    )

    # Assert
    assert note.title == "Groceries"
    assert note.text == "Milk, bread"
    assert note.tags == ["home", "errands"]
    assert note.created_at == datetime(2024, 5, 1, 10, 0, 0)
    assert note.sequence == 0
    assert note.pinned is False
