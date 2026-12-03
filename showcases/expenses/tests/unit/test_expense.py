from datetime import date

from expenses.domain import Category, Expense, Money


# @trace -> D-21, D-5, REQ-9, UC-1, class:Expense
def test_expense_create_preserves_recurring_flag_and_note() -> None:
    # Arrange
    amount = Money.from_text("15.00")
    category = Category.from_text("Food")
    expense_date = date(2024, 1, 15)

    # Act
    expense = Expense.create(amount, category, expense_date, "lunch", True)

    # Assert
    assert expense.recurring is True
    assert expense.note == "lunch"
    assert expense.amount.format() == "CHF 15.00"
    assert expense.category.display_name() == "Food"
    assert expense.date == date(2024, 1, 15)
