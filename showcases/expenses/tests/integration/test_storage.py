"""Integration tests for the SQLite expense repository."""

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from expenses.domain import Category, Expense, Money
from expenses.storage import ExpenseRepository


def _build_expense(amount_text, category_text, date_text, recurring=False, note=""):
    return Expense.create(
        amount=Money.from_text(amount_text),
        category=Category.from_text(category_text),
        date=date.fromisoformat(date_text),
        note=note,
        recurring=recurring,
    )


@pytest.fixture
def repository(tmp_path):
    db_path = tmp_path / "expenses.db"
    repo = ExpenseRepository(str(db_path))
    repo.init_schema()
    return repo


# @trace -> D-13, D-22, REQ-4, REQ-9, UC-2, class:ExpenseRepository, sequence:view-expense-list
def test_find_all_does_not_duplicate_recurring_expense(repository):
    # arrange
    expense = _build_expense("15.00", "Food", "2024-01-15", recurring=True)
    repository.save(expense)

    # act
    stored = repository.find_all_newest_first()

    # assert
    assert len(stored) == 1
    assert stored[0].date == date(2024, 1, 15)
    assert stored[0].recurring is True
    assert stored[0].amount.format() == "CHF 15.00"
    assert stored[0].category.display_name() == "Food"


# @trace -> D-13, REQ-4, UC-2, class:ExpenseRepository, sequence:view-expense-list
def test_find_all_newest_first_orders_by_date_desc(repository):
    # arrange
    repository.save(_build_expense("10.00", "Food", "2024-03-01"))
    repository.save(_build_expense("20.00", "Travel", "2024-03-10"))

    # act
    stored = repository.find_all_newest_first()

    # assert
    assert len(stored) == 2
    assert stored[0].date == date(2024, 3, 10)
    assert stored[0].amount.format() == "CHF 20.00"
    assert stored[1].date == date(2024, 3, 1)
    assert stored[1].amount.format() == "CHF 10.00"


# @trace -> D-8, REQ-5, UC-3, class:ExpenseRepository, sequence:view-monthly-totals
def test_find_by_month_excludes_non_recurring_outside_month(repository):
    # arrange
    repository.save(_build_expense("5.00", "Food", "2024-02-28", recurring=False))

    # act
    projected = repository.find_by_month(2024, 3)

    # assert
    assert projected == []


# @trace -> D-22, REQ-5, REQ-9, UC-3, class:ExpenseRepository, sequence:view-monthly-totals
def test_find_by_month_excludes_recurring_before_own_month(repository):
    # arrange
    repository.save(_build_expense("15.00", "Food", "2024-01-15", recurring=True))

    # act
    projected = repository.find_by_month(2023, 12)

    # assert
    assert projected == []


# @trace -> D-22, REQ-5, REQ-9, UC-3, class:ExpenseRepository, sequence:view-monthly-totals
def test_find_by_month_includes_recurring_in_own_and_later_months(repository):
    # arrange
    repository.save(_build_expense("15.00", "Food", "2024-01-31", recurring=True))

    # act
    january = repository.find_by_month(2024, 1)
    february = repository.find_by_month(2024, 2)
    march = repository.find_by_month(2024, 3)
    december = repository.find_by_month(2024, 12)

    # assert
    assert len(january) == 1
    assert len(february) == 1
    assert len(march) == 1
    assert len(december) == 1
    assert january[0].amount.format() == "CHF 15.00"
    assert february[0].amount.format() == "CHF 15.00"
    assert march[0].amount.format() == "CHF 15.00"
    assert december[0].amount.format() == "CHF 15.00"
    assert january[0].date == date(2024, 1, 31)
    assert december[0].date == date(2024, 1, 31)


# @trace -> D-17, D-22, REQ-6, UC-1, class:ExpenseRepository
def test_save_persists_recurring_flag(repository, tmp_path):
    # arrange
    recurring_expense = _build_expense("15.00", "Food", "2024-01-15", recurring=True)
    non_recurring_expense = _build_expense("4.00", "Travel", "2024-02-20", recurring=False)
    repository.save(recurring_expense)
    repository.save(non_recurring_expense)
    db_path = tmp_path / "expenses.db"

    # act
    connection = sqlite3.connect(str(db_path))
    try:
        rows = connection.execute(
            "SELECT recurring FROM expenses ORDER BY id"
        ).fetchall()
    finally:
        connection.close()
    stored = repository.find_all_newest_first()

    # assert
    assert [int(row[0]) for row in rows] == [1, 0]
    assert len(stored) == 2
    assert stored[0].date == date(2024, 2, 20)
    assert stored[0].recurring is False
    assert stored[1].date == date(2024, 1, 15)
    assert stored[1].recurring is True


# @trace -> D-17, REQ-6, UC-1, class:ExpenseRepository
def test_save_stores_row_with_amount_category_date(tmp_path):
    # arrange
    db_path = tmp_path / "new_expenses.db"
    assert db_path.exists() is False
    repository = ExpenseRepository(str(db_path))
    repository.init_schema()
    expense = _build_expense("12.50", "Food", "2024-03-10", recurring=False)

    # act
    repository.save(expense)
    connection = sqlite3.connect(str(db_path))
    try:
        rows = connection.execute(
            "SELECT amount, category, date FROM expenses"
        ).fetchall()
    finally:
        connection.close()

    # assert
    assert db_path.exists() is True
    assert len(rows) == 1
    assert rows[0][0] == "12.50"
    assert rows[0][1] == "Food"
    assert rows[0][2] == "2024-03-10"
    assert Money.from_text(rows[0][0]).to_decimal() == Decimal("12.50")
