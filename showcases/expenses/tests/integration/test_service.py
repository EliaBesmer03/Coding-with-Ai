from __future__ import annotations

from expenses.service import ExpenseService
from expenses.storage import ExpenseRepository


# @trace -> D-22, REQ-5, REQ-9, UC-1, UC-3, class:ExpenseRepository, class:ExpenseService, sequence:view-monthly-totals
def test_non_recurring_expense_counted_only_in_own_month(tmp_path) -> None:
    # Arrange
    database_path = tmp_path / "expenses.sqlite3"
    repository = ExpenseRepository(str(database_path))
    service = ExpenseService(repository)
    service.initialize()

    service.add_expense("12.50", "Food", "2024-03-15", "", False)

    # Act
    march = service.monthly_totals(2024, 3)
    april = service.monthly_totals(2024, 4)

    # Assert
    assert len(march.lines) == 1
    assert march.lines[0].category.display_name() == "Food"
    assert march.lines[0].total.format() == "CHF 12.50"
    assert march.grand_total.format() == "CHF 12.50"
    assert april.lines == []
    assert april.grand_total.format() == "CHF 0.00"
