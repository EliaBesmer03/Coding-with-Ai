"""SQLite-backed persistence for users with server-assigned ids and left groups."""

from __future__ import annotations

import os
import sqlite3
import threading

from group_chat.chat_service.user import User


# @trace -> class:UserRepository, UC-1, REQ-1, UC-2, REQ-2, UC-8, REQ-12
class UserRepository:
    """Stores users in the server database and returns them with their server-assigned id.

    Users, their sign-up name and language and the groups they have left are
    written to SQLite on the configured database path, so a restarted server
    resolves the same browser-held user id and reloads the same name and
    language (D-24, D-32). A connection is opened per operation so the
    repository is safe to use from worker threads.
    """

    # @trace -> class:UserRepository, UC-1, REQ-1
    # @trace -> REQ-2, REQ-9, REQ-10
    def __init__(self, db_path: str = "group_chat.db") -> None:
        self.__db_path: str = db_path
        self.__users: dict[int, User] = {}
        self.__next_id: int = 1
        self.__lock: threading.Lock = threading.Lock()
        self.__ensure_schema()

    # @trace -> class:UserRepository, UC-1, REQ-1
    # @trace -> REQ-2, REQ-9
    def __connect(self) -> sqlite3.Connection:
        directory = os.path.dirname(self.__db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        connection = sqlite3.connect(self.__db_path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        return connection

    # @trace -> class:UserRepository, UC-1, REQ-1
    def __ensure_schema(self) -> None:
        connection = self.__connect()
        try:
            with connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS users ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "name TEXT NOT NULL, "
                    "language TEXT NOT NULL"
                    ")"
                )
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS user_left_groups ("
                    "user_id INTEGER NOT NULL, "
                    "group_id INTEGER NOT NULL, "
                    "PRIMARY KEY (user_id, group_id)"
                    ")"
                )
        finally:
            connection.close()

    # @trace -> class:UserRepository, UC-1, REQ-1
    # @trace -> REQ-10
    def add(self, user: User) -> User:
        """Store the user and return it with the server-assigned id."""
        with self.__lock:
            connection = self.__connect()
            try:
                with connection:
                    cursor = connection.execute(
                        "INSERT INTO users (name, language) VALUES (?, ?)",
                        (str(user.name), str(user.language)),
                    )
                    user_id = int(cursor.lastrowid)
            finally:
                connection.close()
            user.id = user_id
            if not hasattr(user, "left_group_ids") or user.left_group_ids is None:
                user.left_group_ids = set()
            self.__users[user_id] = user
            if user_id >= self.__next_id:
                self.__next_id = user_id + 1
        return user

    # @trace -> class:UserRepository, UC-2, REQ-2
    # @trace -> REQ-10, REQ-11, REQ-12, REQ-4, REQ-9, UC-4, UC-8
    def get(self, user_id: int) -> User | None:
        """Return the stored user for the given id, or None when it is unknown."""
        connection = self.__connect()
        try:
            row = connection.execute(
                "SELECT id, name, language FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                return None
            left_rows = connection.execute(
                "SELECT group_id FROM user_left_groups WHERE user_id = ?", (user_id,)
            ).fetchall()
        finally:
            connection.close()
        user = User(str(row["name"]), str(row["language"]))
        user.id = int(row["id"])
        user.left_group_ids = {int(left_row["group_id"]) for left_row in left_rows}
        self.__users[user.id] = user
        if user.id >= self.__next_id:
            self.__next_id = user.id + 1
        return user

    # @trace -> class:UserRepository, UC-8, REQ-12
    def mark_left(self, user_id: int, group_id: int) -> User | None:
        """Record that the user has left the group and return the stored user."""
        with self.__lock:
            connection = self.__connect()
            try:
                exists = connection.execute(
                    "SELECT id FROM users WHERE id = ?", (user_id,)
                ).fetchone()
                if exists is None:
                    return None
                with connection:
                    connection.execute(
                        "INSERT OR IGNORE INTO user_left_groups (user_id, group_id) "
                        "VALUES (?, ?)",
                        (user_id, group_id),
                    )
            finally:
                connection.close()
        return self.get(user_id)
