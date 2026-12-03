"""SQLite-backed repositories for groups and messages."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from group_chat.domain.entities import Group, Message


def _set_entity_field(entity: Any, name: str, value: Any) -> None:
    try:
        setattr(entity, name, value)
    except Exception:
        object.__setattr__(entity, name, value)


def _parse_timestamp(value: object) -> datetime:
    text = str(value)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _row_to_group(row: sqlite3.Row) -> Group:
    group = Group.__new__(Group)
    object.__setattr__(group, "id", int(row["id"]))
    object.__setattr__(group, "name", str(row["name"]))
    return group


def _row_to_message(row: sqlite3.Row) -> Message:
    message = Message.__new__(Message)
    object.__setattr__(message, "id", int(row["id"]))
    object.__setattr__(message, "group_id", int(row["group_id"]))
    object.__setattr__(message, "sender_id", int(row["sender_id"]))
    object.__setattr__(message, "sender_name", str(row["sender_name"]))
    object.__setattr__(message, "text", str(row["text"]))
    object.__setattr__(message, "source_language", str(row["source_language"]))
    object.__setattr__(message, "created_at", _parse_timestamp(row["created_at"]))
    return message


# @trace -> class:GroupRepository, UC-3, REQ-3
# @trace -> class:GroupRepository, UC-4, REQ-4, REQ-9, NFR-2
class GroupRepository:
    def __init__(self, db_path: str = "group_chat.db") -> None:
        self.__db_path: str = db_path
        self.__groups: dict[int, Group] = {}
        self.__next_id: int = 1
        self.stores: list[Group] = []
        self.__ensure_schema()

    def __connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.__db_path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        return connection

    def __ensure_schema(self) -> None:
        connection = self.__connect()
        try:
            with connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS groups ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "name TEXT NOT NULL"
                    ")"
                )
        finally:
            connection.close()

    # @trace -> class:GroupRepository, UC-3, REQ-3
    def add(self, group: Group) -> Group:
        name = str(getattr(group, "name"))
        connection = self.__connect()
        try:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO groups (name) VALUES (?)", (name,)
                )
                group_id = int(cursor.lastrowid)
        finally:
            connection.close()
        _set_entity_field(group, "id", group_id)
        self.__groups[group_id] = group
        self.stores.append(group)
        if group_id >= self.__next_id:
            self.__next_id = group_id + 1
        return group

    def get(self, group_id: int) -> Group | None:
        connection = self.__connect()
        try:
            row = connection.execute(
                "SELECT id, name FROM groups WHERE id = ?", (group_id,)
            ).fetchone()
            if row is None:
                return None
            group = _row_to_group(row)
            self.__groups[group_id] = group
            return group
        finally:
            connection.close()

    # @trace -> class:GroupRepository, UC-4, REQ-4, REQ-9, NFR-2
    # @trace -> REQ-11
    def list_all(self) -> list[Group]:
        connection = self.__connect()
        try:
            rows = connection.execute(
                "SELECT id, name FROM groups ORDER BY name COLLATE NOCASE, id"
            ).fetchall()
        finally:
            connection.close()
        groups = [_row_to_group(row) for row in rows]
        self.__groups = {group.id: group for group in groups}
        self.stores = groups
        if groups:
            self.__next_id = max(group.id for group in groups) + 1
        return groups


# @trace -> class:MessageRepository, UC-4, REQ-4, REQ-9, NFR-2
# @trace -> class:MessageRepository, UC-5, REQ-5, NFR-2
# @trace -> class:MessageRepository, UC-6, REQ-7, NFR-2
class MessageRepository:
    def __init__(self, db_path: str = "group_chat.db") -> None:
        self.__db_path: str = db_path
        self.__messages: dict[int, Message] = {}
        self.__next_id: int = 1
        self.stores: list[Message] = []
        self.__ensure_schema()

    def __connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.__db_path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        return connection

    def __ensure_schema(self) -> None:
        connection = self.__connect()
        try:
            with connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS messages ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "group_id INTEGER NOT NULL, "
                    "sender_id INTEGER NOT NULL, "
                    "sender_name TEXT NOT NULL, "
                    "text TEXT NOT NULL, "
                    "source_language TEXT NOT NULL, "
                    "created_at TEXT NOT NULL"
                    ")"
                )
        finally:
            connection.close()

    # @trace -> class:MessageRepository, UC-5, REQ-5, NFR-2
    def add(self, message: Message) -> Message:
        group_id = int(getattr(message, "group_id"))
        sender_id = int(getattr(message, "sender_id", 0))
        sender_name = str(getattr(message, "sender_name", ""))
        text = str(getattr(message, "text", ""))
        source_language = str(getattr(message, "source_language", ""))
        created_at = datetime.now(timezone.utc)

        connection = self.__connect()
        try:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO messages "
                    "(group_id, sender_id, sender_name, text, source_language, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        group_id,
                        sender_id,
                        sender_name,
                        text,
                        source_language,
                        created_at.isoformat(),
                    ),
                )
                message_id = int(cursor.lastrowid)
        finally:
            connection.close()

        _set_entity_field(message, "id", message_id)
        _set_entity_field(message, "created_at", created_at)
        self.__messages[message_id] = message
        self.stores.append(message)
        if message_id >= self.__next_id:
            self.__next_id = message_id + 1
        return message

    def get(self, message_id: int) -> Message | None:
        connection = self.__connect()
        try:
            row = connection.execute(
                "SELECT id, group_id, sender_id, sender_name, text, source_language, created_at "
                "FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            if row is None:
                return None
            message = _row_to_message(row)
            self.__messages[message_id] = message
            return message
        finally:
            connection.close()

    # @trace -> class:MessageRepository, UC-4, REQ-4, REQ-9, NFR-2
    # @trace -> REQ-11
    def list_by_group(self, group_id: int) -> list[Message]:
        connection = self.__connect()
        try:
            rows = connection.execute(
                "SELECT id, group_id, sender_id, sender_name, text, source_language, created_at "
                "FROM messages WHERE group_id = ? "
                "ORDER BY created_at ASC, id ASC",
                (group_id,),
            ).fetchall()
        finally:
            connection.close()
        messages = [_row_to_message(row) for row in rows]
        for message in messages:
            self.__messages[message.id] = message
        return messages
