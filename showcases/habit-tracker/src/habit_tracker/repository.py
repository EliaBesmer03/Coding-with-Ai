"""SQLite-backed persistence boundary for habits and their completion dates."""

from __future__ import annotations

import sqlite3
import threading
from datetime import date

from habit_tracker.model import Habit


# @trace -> class:HabitRepository, UC-1, REQ-7
class HabitRepository:
    """Store, rehydrate, look up, update and delete habits with their completions."""

    __path: str
    __connection: sqlite3.Connection
    __lock: threading.RLock
    _habits: list[Habit]

    # @trace -> class:HabitRepository, UC-6, REQ-7
    def __init__(self, path: str) -> None:
        """Open the SQLite database file at *path* and ensure its schema exists."""
        self.__path = path
        self.__lock = threading.RLock()
        self.__connection = sqlite3.connect(path, check_same_thread=False)
        self.__connection.execute("PRAGMA foreign_keys = ON")
        self._habits = []
        self.__create_schema()

    # @trace -> class:HabitRepository, UC-6, REQ-7
    def __create_schema(self) -> None:
        """Create the habit and completion tables when they are missing."""
        with self.__lock, self.__connection:
            self.__connection.execute(
                """
                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL UNIQUE,
                    created_on TEXT NOT NULL
                )
                """
            )
            self.__connection.execute(
                """
                CREATE TABLE IF NOT EXISTS completions (
                    habit_id INTEGER NOT NULL,
                    completed_on TEXT NOT NULL,
                    PRIMARY KEY (habit_id, completed_on),
                    FOREIGN KEY (habit_id) REFERENCES habits (id) ON DELETE CASCADE
                )
                """
            )

    # @trace -> class:HabitRepository, UC-2, REQ-2
    def __name_key(self, name: str) -> str:
        """Normalize a habit name for case-insensitive, space-insensitive matching."""
        return name.strip().casefold()

    # @trace -> class:HabitRepository, UC-1, REQ-7
    def __load_completions(self, habit_id: int) -> list[date]:
        """Read all stored completion dates of one habit, ordered by date."""
        rows = self.__connection.execute(
            "SELECT completed_on FROM completions WHERE habit_id = ? ORDER BY completed_on",
            (habit_id,),
        ).fetchall()
        return [date.fromisoformat(row[0]) for row in rows]

    # @trace -> class:HabitRepository, UC-1, REQ-7, REQ-4, UC-6
    def load(self) -> list[Habit]:
        """Rehydrate every stored habit with its creation date and completion dates."""
        with self.__lock:
            rows = self.__connection.execute(
                "SELECT id, name, created_on FROM habits ORDER BY id"
            ).fetchall()
            habits: list[Habit] = []
            for habit_id, name, created_on in rows:
                completions = self.__load_completions(habit_id)
                habits.append(
                    Habit(habit_id, name, date.fromisoformat(created_on), completions)
                )
            self._habits = habits
            return list(habits)

    # @trace -> class:HabitRepository, UC-1, REQ-7, REQ-11, REQ-5, REQ-6
    def list_all(self) -> list[Habit]:
        """Return all habits currently held in memory, in insertion order."""
        with self.__lock:
            return list(self._habits)

    # @trace -> class:HabitRepository, UC-3, REQ-7, UC-4, REQ-3, REQ-4, REQ-5, REQ-6, REQ-8, REQ-9
    def find_by_id(self, habit_id: int) -> Habit | None:
        """Return the habit with *habit_id*, or None when no such habit exists."""
        with self.__lock:
            for habit in self._habits:
                if habit.id == habit_id:
                    return habit
            return None

    # @trace -> class:HabitRepository, UC-2, REQ-2, REQ-1, REQ-11, REQ-7
    def find_by_name(self, name: str) -> Habit | None:
        """Return the habit whose name matches ignoring case and surrounding spaces."""
        key = self.__name_key(name)
        with self.__lock:
            for habit in self._habits:
                if self.__name_key(habit.name) == key:
                    return habit
            return None

    # @trace -> class:HabitRepository, UC-2, REQ-2, REQ-7, REQ-1, REQ-11
    def add(self, habit: Habit) -> None:
        """Persist a new habit, storing a copy with the new identifier.

        The given habit object is left unchanged: its identifier is not
        assigned here. The inserted row is read back into a fresh Habit with
        the database-assigned identifier and the same name, creation date and
        completion dates, and that copy is added to the in-memory list.
        """
        with self.__lock, self.__connection:
            cursor = self.__connection.execute(
                "INSERT INTO habits (name, name_key, created_on) VALUES (?, ?, ?)",
                (habit.name, self.__name_key(habit.name), habit.created_on.isoformat()),
            )
            habit_id = int(cursor.lastrowid if cursor.lastrowid is not None else 0)
            for completed_on in habit.completions:
                self.__connection.execute(
                    "INSERT OR IGNORE INTO completions (habit_id, completed_on) VALUES (?, ?)",
                    (habit_id, completed_on.isoformat()),
                )
            stored = Habit(
                habit_id,
                habit.name,
                habit.created_on,
                list(habit.completions),
            )
            self._habits.append(stored)

    # @trace -> class:HabitRepository, UC-3, REQ-7, UC-4, REQ-3, REQ-4, REQ-5, REQ-6, REQ-8, REQ-9
    def update(self, habit: Habit) -> None:
        """Persist the habit's stored row and the current set of its completion dates."""
        with self.__lock, self.__connection:
            self.__connection.execute(
                "UPDATE habits SET name = ?, name_key = ?, created_on = ? WHERE id = ?",
                (
                    habit.name,
                    self.__name_key(habit.name),
                    habit.created_on.isoformat(),
                    habit.id,
                ),
            )
            self.__connection.execute(
                "DELETE FROM completions WHERE habit_id = ?", (habit.id,)
            )
            for completed_on in habit.completions:
                self.__connection.execute(
                    "INSERT OR IGNORE INTO completions (habit_id, completed_on) VALUES (?, ?)",
                    (habit.id, completed_on.isoformat()),
                )
            if self.find_by_id(habit.id) is None:
                self._habits.append(habit)

    # @trace -> class:HabitRepository, UC-5, REQ-10, REQ-7
    def delete(self, habit_id: int) -> None:
        """Remove the habit and all of its completion dates from storage."""
        with self.__lock, self.__connection:
            self.__connection.execute(
                "DELETE FROM completions WHERE habit_id = ?", (habit_id,)
            )
            self.__connection.execute("DELETE FROM habits WHERE id = ?", (habit_id,))
            self._habits = [habit for habit in self._habits if habit.id != habit_id]
