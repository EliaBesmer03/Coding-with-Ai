from datetime import date

from flask import render_template

from expenses.domain import Expense, MonthlyTotals, ValidationError
from expenses.service import ExpenseService


# @trace -> class:ExpenseController, UC-1, REQ-1, REQ-2, REQ-3, REQ-6, REQ-8, REQ-9, UC-2, REQ-4, REQ-5, REQ-7, UC-3
class ExpenseController:
    """Handles browser requests for the expense tracker UI."""

    # @trace -> class:ExpenseController, UC-2, REQ-2, REQ-4, REQ-6, REQ-9
    def __init__(self, service: ExpenseService) -> None:
        self.__service: ExpenseService = service
        self.__service.initialize()

    # @trace -> class:ExpenseController, UC-2, UC-3, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def index(self) -> str:
        expenses: list[Expense] = self.__service.list_expenses()
        today: date = date.today()
        totals: MonthlyTotals = self.__service.monthly_totals(today.year, today.month)
        return self.__render(
            expenses,
            "",
            self.__empty_form(),
            today.year,
            today.month,
            totals,
        )

    # @trace -> class:ExpenseController, UC-1, UC-2, UC-3, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9
    def create(
        self,
        amount_text: str,
        category_text: str,
        date_text: str,
        note_text: str,
        recurring: bool,
    ) -> str:
        try:
            self.__service.add_expense(
                amount_text,
                category_text,
                date_text,
                note_text,
                recurring,
            )
        except ValidationError as error:
            expenses: list[Expense] = self.__service.list_expenses()
            today: date = date.today()
            totals: MonthlyTotals = self.__service.monthly_totals(today.year, today.month)
            form: dict[str, str] = {
                "amount": amount_text,
                "category": category_text,
                "date": date_text,
                "note": note_text,
                "recurring": "on" if recurring else "",
            }
            return self.__render(
                expenses,
                error.message,
                form,
                today.year,
                today.month,
                totals,
            )

        expenses = self.__service.list_expenses()
        today = date.today()
        totals = self.__service.monthly_totals(today.year, today.month)
        return self.__render(
            expenses,
            "",
            self.__empty_form(),
            today.year,
            today.month,
            totals,
        )

    # @trace -> class:ExpenseController, UC-2, UC-3, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def monthly(self, year: int, month: int) -> str:
        expenses: list[Expense] = self.__service.list_expenses()
        totals: MonthlyTotals = self.__service.monthly_totals(year, month)
        return self.__render(
            expenses,
            "",
            self.__empty_form(),
            year,
            month,
            totals,
        )

    def __render(
        self,
        expenses: list[Expense],
        error: str,
        form: dict[str, str],
        year: int,
        month: int,
        totals: MonthlyTotals,
    ) -> str:
        expense_views: list[dict[str, str]] = [
            self.__expense_view(expense) for expense in expenses
        ]
        monthly_view: dict[str, object] = self.__monthly_view(totals)
        selected_month: str = f"{year:04d}-{month:02d}"
        return render_template(
            "index.html",
            expenses=expense_views,
            error=error,
            form=form,
            monthly=monthly_view,
            selected_month=selected_month,
        )

    # @trace -> class:ExpenseController, UC-1, UC-2, UC-3, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9
    def __expense_view(self, expense: Expense) -> dict[str, str]:
        amount_text: str = expense.amount.format()
        category_text: str = expense.category.display_name()
        date_text: str = str(expense.date)
        return {
            "amount": amount_text,
            "category": category_text,
            "date": date_text,
            "note": expense.note,
        }

    # @trace -> class:ExpenseController, UC-2, UC-3, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def __monthly_view(self, totals: MonthlyTotals) -> dict[str, object]:
        lines: list[dict[str, str]] = []
        for line in totals.lines:
            category_text: str = line.category.display_name()
            total_text: str = line.total.format()
            lines.append({"category": category_text, "total": total_text})
        grand_total_text: str = totals.grand_total.format()
        return {
            "has_selection": True,
            "lines": lines,
            "grand_total": grand_total_text,
        }

    def __empty_form(self) -> dict[str, str]:
        return {
            "amount": "",
            "category": "",
            "date": "",
            "note": "",
            "recurring": "",
        }
