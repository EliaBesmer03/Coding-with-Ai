"""The server-side SQLite store kept in the database file on the Docker volume."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

DEFAULT_DB_PATH: str = "/data/tictactoe.db"

_SCHEMA: str = (
    "CREATE TABLE IF NOT EXISTS items ("
    "identifier TEXT NOT NULL, "
    "key TEXT NOT NULL, "
    "value TEXT NOT NULL, "
    "PRIMARY KEY (identifier, key))"
)


# @trace -> class:SqliteStore, UC-5, REQ-10, REQ-13, CON-4
# @trace -> class:SqliteStore, UC-6, REQ-11, REQ-12
# @trace -> class:SqliteStore, UC-7, REQ-13, CON-4
class SqliteStore:
    """The SQLite database file on the Docker volume, scoped per browser identifier."""

    def __init__(self, db_path: str | None = None) -> None:
        self.__db_path: str = (
            db_path or os.environ.get("TICTACTOE_DB_PATH") or DEFAULT_DB_PATH
        )
        self.ensure_schema()

    def __connect(self) -> sqlite3.Connection:
        Path(self.__db_path).parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.__db_path)

    # @trace -> class:SqliteStore, UC-5, REQ-10, REQ-13, CON-4
    # @trace -> class:SqliteStore, UC-6, REQ-11, REQ-12
    # @trace -> class:SqliteStore, UC-7, REQ-13, CON-4
    def ensure_schema(self) -> None:
        """Create the database file and its items table when they do not exist yet."""
        with closing(self.__connect()) as connection:
            connection.execute(_SCHEMA)
            connection.commit()

    # @trace -> class:SqliteStore, UC-1, REQ-1, REQ-2, REQ-5, CON-1, CON-4
    # @trace -> class:SqliteStore, UC-5, REQ-10, REQ-13
    # @trace -> class:SqliteStore, UC-6, REQ-11, REQ-12
    # @trace -> class:SqliteStore, UC-7, REQ-13, CON-4
    def get_item(self, key: str, identifier: str) -> str | None:
        """Return the stored value for the key and browser identifier, or None."""
        with closing(self.__connect()) as connection:
            row = connection.execute(
                "SELECT value FROM items WHERE identifier = ? AND key = ?",
                (identifier, key),
            ).fetchone()
        if row is None:
            return None
        return str(row[0])

    # @trace -> class:SqliteStore, UC-2, REQ-3, REQ-4, REQ-5, CON-4
    # @trace -> class:SqliteStore, UC-3, REQ-6, REQ-7, REQ-8
    # @trace -> class:SqliteStore, UC-4, REQ-9, REQ-10
    # @trace -> class:SqliteStore, UC-6, REQ-11, REQ-12
    def set_item(self, key: str, value: str, identifier: str) -> None:
        """Store the value for the key and browser identifier, replacing any previous value."""
        with closing(self.__connect()) as connection:
            connection.execute(
                "INSERT INTO items (identifier, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(identifier, key) DO UPDATE SET value = excluded.value",
                (identifier, key, value),
            )
            connection.commit()

    # @trace -> class:SqliteStore, UC-3, REQ-6, REQ-7, REQ-8, CON-4
    # @trace -> class:SqliteStore, UC-6, REQ-11, REQ-12
    # @trace -> class:SqliteStore, UC-7, REQ-13
    def remove_item(self, key: str, identifier: str) -> None:
        """Remove the stored value for the key and browser identifier, if present."""
        with closing(self.__connect()) as connection:
            connection.execute(
                "DELETE FROM items WHERE identifier = ? AND key = ?",
                (identifier, key),
            )
            connection.commit()
