from datetime import date
from decimal import Decimal

import pytest

from expenses.domain import Category, Expense, Money, ValidationError
from expenses.service import ExpenseService


class RecordingRepository:
    def __init__(self, month_expenses=None):
        self.saved = []
        self.month_expenses = list(month_expenses or [])
        self.initialized = False

    def save(self, expense):
        self.saved.append(expense)
        return expense

    def find_by_month(self, year, month):
        return list(self.month_expenses)

    def find_all_newest_first(self):
        return list(self.saved)

    def init_schema(self):
        self.initialized = True


def build_expense(amount_text, category_text, date_text, note_text, recurring):
    return Expense.create(
        Money.from_text(amount_text),
        Category.from_text(category_text),
        date.fromisoformat(date_text),
        note_text,
        recurring,
    )


# @trace -> D-11, D-9, REQ-1, REQ-2, REQ-3, UC-1, class:ExpenseService, class:ValidationError, sequence:add-expense
def test_add_expense_invalid_inputs_raise_field_validation_errors():
    # Arrange
    whitespace_repo = RecordingRepository()
    whitespace_service = ExpenseService(whitespace_repo)

    # Act
    with pytest.raises(ValidationError) as whitespace_error:
        whitespace_service.add_expense("12.50", "   ", "2024-03-10", "", False)

    # Assert
    assert whitespace_error.value.field == "category"
    assert whitespace_error.value.message == "Category must not be empty."
    assert whitespace_repo.saved == []

    # Arrange
    non_numeric_repo = RecordingRepository()
    non_numeric_service = ExpenseService(non_numeric_repo)

    # Act
    with pytest.raises(ValidationError) as non_numeric_error:
        non_numeric_service.add_expense("abc", "Food", "2024-03-10", "", False)

    # Assert
    assert non_numeric_error.value.field == "amount"
    assert non_numeric_error.value.message == "Amount must be a positive number with at most two decimals."
    assert non_numeric_repo.saved == []

    # Arrange
    invalid_date_repo = RecordingRepository()
    invalid_date_service = ExpenseService(invalid_date_repo)

    # Act
    with pytest.raises(ValidationError) as invalid_date_error:
        invalid_date_service.add_expense("12.50", "Food", "2024-02-30", "", False)

    # Assert
    assert invalid_date_error.value.field == "date"
    assert invalid_date_error.value.message == "Date is invalid."
    assert invalid_date_repo.saved == []

    # Arrange
    too_many_decimals_repo = RecordingRepository()
    too_many_decimals_service = ExpenseService(too_many_decimals_repo)

    # Act
    with pytest.raises(ValidationError) as too_many_decimals_error:
        too_many_decimals_service.add_expense("12.345", "Food", "2024-03-10", "", False)

    # Assert
    assert too_many_decimals_error.value.field == "amount"
    assert too_many_decimals_error.value.message == "Amount must be a positive number with at most two decimals."
    assert too_many_decimals_repo.saved == []


# @trace -> D-9, REQ-1, UC-1, class:ExpenseService, class:ValidationError, sequence:add-expense
def test_add_expense_missing_required_fields_raise_validation_errors():
    # Arrange
    repository = RecordingRepository()
    service = ExpenseService(repository)

    # Act
    with pytest.raises(ValidationError) as missing_amount_error:
        service.add_expense("", "Food", "2024-03-10", "", False)

    # Assert
    assert missing_amount_error.value.field == "amount"
    assert missing_amount_error.value.message == "Amount is required."
    assert repository.saved == []

    # Act
    with pytest.raises(ValidationError) as missing_category_error:
        service.add_expense("12.50", "", "2024-03-10", "", False)

    # Assert
    assert missing_category_error.value.field == "category"
    assert missing_category_error.value.message == "Category is required."
    assert repository.saved == []

    # Act
    with pytest.raises(ValidationError) as missing_date_error:
        service.add_expense("12.50", "Food", "", "", False)

    # Assert
    assert missing_date_error.value.field == "date"
    assert missing_date_error.value.message == "Date is required."
    assert repository.saved == []


# @trace -> D-22, REQ-1, REQ-9, UC-1, class:ExpenseService, sequence:add-expense
def test_add_expense_recurring_creates_exactly_one_with_flag():
    # Arrange
    repository = RecordingRepository()
    service = ExpenseService(repository)

    # Act
    created = service.add_expense("15.00", "Food", "2024-01-15", "", True)

    # Assert
    assert created.recurring is True
    assert created.amount.format() == "CHF 15.00"
    assert created.category.display_name() == "Food"
    assert created.date == date(2024, 1, 15)
    assert len(repository.saved) == 1
    assert repository.saved[0].recurring is True
    assert repository.saved[0].amount.format() == "CHF 15.00"
    assert repository.saved[0].category.display_name() == "Food"
    assert repository.saved[0].date == date(2024, 1, 15)


# @trace -> D-2, REQ-1, REQ-9, UC-1, class:ExpenseService, sequence:add-expense
def test_add_expense_valid_non_recurring_creates_exactly_one():
    # Arrange
    repository = RecordingRepository()
    service = ExpenseService(repository)

    # Act
    created = service.add_expense("12.50", "Food", "2024-03-10", "lunch", False)

    # Assert
    assert created.recurring is False
    assert created.amount.format() == "CHF 12.50"
    assert created.category.display_name() == "Food"
    assert created.date == date(2024, 3, 10)
    assert created.note == "lunch"
    assert len(repository.saved) == 1
    assert repository.saved[0].recurring is False
    assert repository.saved[0].amount.format() == "CHF 12.50"
    assert repository.saved[0].category.display_name() == "Food"
    assert repository.saved[0].date == date(2024, 3, 10)
    assert repository.saved[0].note == "lunch"


# @trace -> D-11, REQ-1, REQ-8, UC-1, class:ExpenseService, class:ValidationError, sequence:add-expense
def test_add_expense_zero_with_recurring_checked_rejected():
    # Arrange
    repository = RecordingRepository()
    service = ExpenseService(repository)

    # Act
    with pytest.raises(ValidationError) as error:
        service.add_expense("0", "Food", "2024-03-10", "", True)

    # Assert
    assert error.value.field == "amount"
    assert error.value.message == "Amount must be a positive number with at most two decimals."
    assert repository.saved == []


# @trace -> D-14, REQ-5, UC-3, class:ExpenseService, class:MonthlyTotals, sequence:view-monthly-totals
def test_monthly_totals_excludes_categories_not_projected():
    # Arrange
    recurring_food = build_expense("15.00", "Food", "2024-01-15", "", True)
    non_recurring_travel = build_expense("5.00", "Travel", "2024-05-02", "", False)
    repository = RecordingRepository([recurring_food, non_recurring_travel])
    service = ExpenseService(repository)

    # Act
    totals = service.monthly_totals(2024, 5)

    # Assert
    assert totals.year == 2024
    assert totals.month == 5
    assert len(totals.lines) == 2
    lines_by_name = {line.category.display_name(): line.total.format() for line in totals.lines}
    assert lines_by_name == {"Food": "CHF 15.00", "Travel": "CHF 5.00"}
    assert totals.grand_total.format() == "CHF 20.00"


# @trace -> D-14, REQ-7, UC-3, class:ExpenseService, class:MonthlyTotals, sequence:view-monthly-totals
def test_monthly_totals_grand_total_equals_sum_of_lines():
    # Arrange
    food_twenty = build_expense("20.00", "Food", "2024-03-01", "", False)
    food_thirty = build_expense("30.00", "Food", "2024-03-02", "", False)
    travel_ten = build_expense("10.00", "Travel", "2024-03-03", "", False)
    repository = RecordingRepository([food_twenty, food_thirty, travel_ten])
    service = ExpenseService(repository)

    # Act
    totals = service.monthly_totals(2024, 3)

    # Assert
    assert len(totals.lines) == 2
    lines_by_name = {line.category.display_name(): line.total.format() for line in totals.lines}
    assert lines_by_name == {"Food": "CHF 50.00", "Travel": "CHF 10.00"}
    sum_of_lines = sum((line.total.to_decimal() for line in totals.lines), Decimal("0.00"))
    assert sum_of_lines == Decimal("60.00")
    assert totals.grand_total.to_decimal() == sum_of_lines
    assert totals.grand_total.format() == "CHF 60.00"


# @trace -> D-14, D-6, REQ-3, REQ-5, UC-3, class:Category, class:ExpenseService, sequence:view-monthly-totals
def test_monthly_totals_groups_case_insensitive_categories():
    # Arrange
    food_upper = build_expense("20.00", "Food", "2024-03-01", "", False)
    food_lower = build_expense("30.00", "food", "2024-03-02", "", False)
    travel = build_expense("10.00", "Travel", "2024-03-03", "", False)
    repository = RecordingRepository([food_upper, food_lower, travel])
    service = ExpenseService(repository)

    # Act
    totals = service.monthly_totals(2024, 3)

    # Assert
    assert len(totals.lines) == 2
    lines_by_name = {line.category.display_name(): line.total.format() for line in totals.lines}
    assert lines_by_name == {"Food": "CHF 50.00", "Travel": "CHF 10.00"}
    assert totals.grand_total.format() == "CHF 60.00"


# @trace -> D-14, REQ-7, UC-3, class:ExpenseService, class:MonthlyTotals, sequence:view-monthly-totals
def test_monthly_totals_no_expenses_returns_zero_grand_total():
    # Arrange
    repository = RecordingRepository([])
    service = ExpenseService(repository)

    # Act
    totals = service.monthly_totals(2024, 3)

    # Assert
    assert totals.year == 2024
    assert totals.month == 3
    assert totals.lines == []
    assert totals.grand_total.format() == "CHF 0.00"
