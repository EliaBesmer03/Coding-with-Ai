from __future__ import annotations

from datetime import date
from decimal import Decimal

from expenses.domain import (
    Category,
    CategoryTotal,
    Expense,
    Money,
    MonthlyTotals,
    ValidationError,
)
from expenses.storage import ExpenseRepository


# @trace -> class:ExpenseService, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9, UC-2, REQ-4, UC-3, REQ-5, REQ-7
class ExpenseService:
    __repository: ExpenseRepository

    def __init__(self, repository: ExpenseRepository) -> None:
        self.__repository = repository

    # @trace -> class:ExpenseService, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9
    def add_expense(
        self,
        amount_text: str,
        category_text: str,
        date_text: str,
        note_text: str,
        recurring: bool,
    ) -> Expense:
        if not amount_text:
            raise ValidationError(field="amount", message="Amount is required.")
        if not category_text:
            raise ValidationError(field="category", message="Category is required.")
        if not date_text:
            raise ValidationError(field="date", message="Date is required.")

        amount = Money.from_text(amount_text)
        category = Category.from_text(category_text)
        expense_date = self.__validate_date(date_text)
        expense = Expense.create(amount, category, expense_date, note_text, recurring)
        return self.__repository.save(expense)

    # @trace -> class:ExpenseService, UC-2, REQ-2, REQ-4, REQ-6, REQ-9
    def list_expenses(self) -> list[Expense]:
        return self.__repository.find_all_newest_first()

    # @trace -> class:ExpenseService, UC-3, REQ-2, REQ-3, REQ-5, REQ-7, REQ-9
    def monthly_totals(self, year: int, month: int) -> MonthlyTotals:
        expenses = self.__repository.find_by_month(year, month)

        grouped: dict[str, list[Expense]] = {}
        for expense in expenses:
            grouped.setdefault(expense.category.key(), []).append(expense)

        lines: list[CategoryTotal] = []
        grand_total = Money(Decimal("0.00"))

        for key in sorted(grouped):
            category_expenses = grouped[key]
            earliest = min(
                category_expenses,
                key=lambda expense: (expense.date, expense.id),
            )
            category = earliest.category
            total = category_expenses[0].amount
            for expense in category_expenses[1:]:
                total = total.add(expense.amount)

            line = CategoryTotal.create(category, total)
            lines.append(line)
            grand_total = grand_total.add(line.total)

        return MonthlyTotals.create(year, month, lines, grand_total)

    # @trace -> class:ExpenseService, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9
    def __validate_date(self, date_text: str) -> date:
        try:
            return date.fromisoformat(date_text)
        except ValueError as exc:
            raise ValidationError(field="date", message="Date is invalid.") from exc

    # @trace -> class:ExpenseService, UC-2, REQ-2, REQ-4, REQ-6, REQ-9
    def initialize(self) -> None:
        self.__repository.init_schema()
