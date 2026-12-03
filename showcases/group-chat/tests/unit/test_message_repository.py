"""SQLite-backed message repository tests."""
from datetime import datetime, timezone

import group_chat.storage.repositories as repositories
from group_chat.domain.entities import Message


FROZEN_TIMESTAMP = datetime(2024, 3, 15, 10, 30, 0, tzinfo=timezone.utc)


class FrozenDateTime:
    @classmethod
    def now(cls, tz=None):
        return FROZEN_TIMESTAMP

    @classmethod
    def fromisoformat(cls, value):
        return datetime.fromisoformat(value)


# @trace -> D-30, D-7, REQ-5, REQ-9, UC-5, class:MessageRepository
def test_add_assigns_server_id_and_timestamp(tmp_path, monkeypatch):
    monkeypatch.setattr(repositories, "datetime", FrozenDateTime)
    db_path = str(tmp_path / "messages.db")
    repository = repositories.MessageRepository(db_path)
    message = Message(
        group_id=1,
        sender_id=1,
        sender_name="Tom",
        source_language="en",
        text="hello",
    )

    stored = repository.add(message)

    assert stored.id > 0
    assert stored.created_at == FROZEN_TIMESTAMP
    assert stored.text == "hello"


# @trace -> D-14, D-30, NFR-2, REQ-7, REQ-9, UC-4, UC-6, class:MessageRepository
def test_list_by_group_orders_by_created_at_then_id(tmp_path, monkeypatch):
    monkeypatch.setattr(repositories, "datetime", FrozenDateTime)
    db_path = str(tmp_path / "messages.db")
    repository = repositories.MessageRepository(db_path)
    first = repository.add(Message(7, 1, "Tom", "en", "first"))
    second = repository.add(Message(7, 1, "Tom", "en", "second"))
    third = repository.add(Message(7, 1, "Tom", "en", "third"))

    first_read = repository.list_by_group(7)
    second_read = repository.list_by_group(7)

    first_ids = [message.id for message in first_read]
    second_ids = [message.id for message in second_read]

    assert len(first_read) == 3
    assert len(set(first_ids)) == 3
    assert first_ids == [first.id, second.id, third.id]
    assert first_ids == sorted(first_ids)
    assert second_ids == first_ids
    assert [message.created_at for message in first_read] == [
        FROZEN_TIMESTAMP,
        FROZEN_TIMESTAMP,
        FROZEN_TIMESTAMP,
    ]
    assert {message.text for message in first_read} == {"first", "second", "third"}


# @trace -> D-24, REQ-9, UC-4, component:Storage
def test_messages_survive_repository_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(repositories, "datetime", FrozenDateTime)
    db_path = str(tmp_path / "messages.db")
    repository = repositories.MessageRepository(db_path)
    first = repository.add(Message(3, 2, "Ana", "es", "first"))
    second = repository.add(Message(3, 2, "Ana", "es", "second"))
    del repository

    restarted = repositories.MessageRepository(db_path)
    history = restarted.list_by_group(3)

    assert len(history) == 2
    assert [message.text for message in history] == ["first", "second"]
    assert [message.id for message in history] == [first.id, second.id]
