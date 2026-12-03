"""SQLite persistence for expenses.

This module implements :class:`ExpenseRepository`, the only class that knows
about the server-side SQLite database file. It offers schema initialisation, a
single insert, a newest-first full list and a month-filtered read that projects
recurring expenses into their own and every later month. There is no update and
no delete operation, because recorded expenses are immutable.
"""

import calendar
import sqlite3
from datetime import date

from expenses.domain import Category, Expense, Money

__all__ = ["ExpenseRepository"]

_SCHEMA_STATEMENT = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    amount TEXT NOT NULL,
    category TEXT NOT NULL,
    date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    recurring INTEGER NOT NULL DEFAULT 0
)
"""

_NOTE_COLUMN_NAME = "note"
_NOTE_COLUMN_DEFINITION = "note TEXT NOT NULL DEFAULT ''"
_RECURRING_COLUMN_NAME = "recurring"
_RECURRING_COLUMN_DEFINITION = "recurring INTEGER NOT NULL DEFAULT 0"

_SELECT_COLUMNS = "SELECT id, amount, category, date, note, recurring FROM expenses"


def _row_to_expense(row: tuple[int, str, str, str, str, int]) -> Expense:
    """Rebuild an :class:`Expense` entity from a stored SQLite row."""
    return Expense(
        id=int(row[0]),
        amount=Money.from_text(row[1]),
        category=Category.from_text(row[2]),
        date=date.fromisoformat(row[3]),
        note=row[4],
        recurring=bool(int(row[5])),
    )


def _amount_to_storage_text(money: Money) -> str:
    """Return the canonical two-decimal numeric text for a money value.

    The stored representation is the value object's amount with exactly two
    decimal places, read through the approved ``Money.to_decimal()`` accessor.
    It deliberately does not use Money.format(), because the display formatter
    (CHF prefix, separators) is a presentation concern and must not determine
    the database representation.
    """
    return f"{money.to_decimal():.2f}"


# @trace -> class:ExpenseRepository, UC-1, REQ-6, REQ-9
# @trace -> class:ExpenseRepository, UC-2, REQ-4, REQ-9
# @trace -> class:ExpenseRepository, UC-3, REQ-5, REQ-9
class ExpenseRepository:
    """Reads and writes expenses in the server-side SQLite database file.

    The repository owns the database path and exposes exactly the operations
    the use cases need: schema initialisation, insert, newest-first full list
    and month-filtered read. No update or delete access exists.
    """

    # Association to the expenses read from and written to the SQLite file.
    stores: list[Expense]

    # @trace -> class:ExpenseRepository, UC-1, REQ-6, REQ-9
    def __init__(self, db_path: str) -> None:
        self.__db_path: str = db_path

    # @trace -> class:ExpenseRepository, UC-2, REQ-6, REQ-2, REQ-4, REQ-9
    def init_schema(self) -> None:
        """Create the expenses table and upgrade older SQLite files (idempotent).

        A database file written before the optional note column or the recurring
        flag existed still has a table without them; the upgrade adds the
        missing columns, with the recurring flag defaulting to 0, before any
        read or write lists them.
        """
        connection = sqlite3.connect(self.__db_path)
        try:
            connection.execute(_SCHEMA_STATEMENT)
            self.__upgrade_columns(connection)
            connection.commit()
        finally:
            connection.close()

    @staticmethod
    def __upgrade_columns(connection: sqlite3.Connection) -> None:
        """Add the optional note and recurring columns when they are missing."""
        existing_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(expenses)")
        }
        if _NOTE_COLUMN_NAME not in existing_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN " + _NOTE_COLUMN_DEFINITION
            )
        if _RECURRING_COLUMN_NAME not in existing_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN " + _RECURRING_COLUMN_DEFINITION
            )

    # @trace -> class:ExpenseRepository, UC-1, REQ-6, REQ-1, REQ-2, REQ-3, REQ-8, REQ-9
    def save(self, expense: Expense) -> Expense:
        """Insert the given expense, including its recurring flag, once."""
        connection = sqlite3.connect(self.__db_path)
        try:
            cursor = connection.execute(
                "INSERT INTO expenses (amount, category, date, note, recurring) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    _amount_to_storage_text(expense.amount),
                    expense.category.display_name(),
                    expense.date.isoformat(),
                    expense.note,
                    1 if expense.recurring else 0,
                ),
            )
            connection.commit()
            stored = Expense(
                id=int(cursor.lastrowid),
                amount=expense.amount,
                category=expense.category,
                date=expense.date,
                note=expense.note,
                recurring=expense.recurring,
            )
        finally:
            connection.close()
        return stored

    # @trace -> class:ExpenseRepository, UC-2, REQ-4, REQ-2, REQ-6, REQ-9
    def find_all_newest_first(self) -> list[Expense]:
        """Return every stored expense once, sorted by date with the newest first."""
        connection = sqlite3.connect(self.__db_path)
        try:
            rows = connection.execute(
                _SELECT_COLUMNS + " ORDER BY date DESC, id DESC"
            ).fetchall()
        finally:
            connection.close()
        return [_row_to_expense(row) for row in rows]

    # @trace -> class:ExpenseRepository, UC-3, REQ-5, REQ-2, REQ-3, REQ-7, REQ-9
    def find_by_month(self, year: int, month: int) -> list[Expense]:
        """Return the projection of stored expenses for the given year and month.

        Non-recurring expenses count only when dated inside the selected month;
        recurring expenses count in their own month and in every later month, so
        they are selected when their date is on or before the end of the month.
        The recurring flag is never materialised into extra rows.
        """
        month_prefix = f"{year:04d}-{month:02d}"
        last_day = calendar.monthrange(year, month)[1]
        month_end = f"{month_prefix}-{last_day:02d}"
        connection = sqlite3.connect(self.__db_path)
        try:
            rows = connection.execute(
                _SELECT_COLUMNS
                + " WHERE (recurring = 0 AND substr(date, 1, 7) = ?)"
                + " OR (recurring = 1 AND date <= ?)"
                + " ORDER BY date DESC, id DESC",
                (month_prefix, month_end),
            ).fetchall()
        finally:
            connection.close()
        return [_row_to_expense(row) for row in rows]
