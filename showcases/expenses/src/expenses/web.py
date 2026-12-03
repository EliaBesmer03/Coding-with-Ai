# @trace -> CON-1, CON-2, REQ-6
import os
from datetime import date

from flask import Flask, request

from expenses.controller import ExpenseController
from expenses.service import ExpenseService
from expenses.storage import ExpenseRepository

_DB_PATH_ENV: str = "EXPENSES_DB_PATH"
_DEFAULT_DB_PATH: str = "expenses.db"


# @trace -> CON-1, CON-2, REQ-6
def _database_path() -> str:
    return os.environ.get(_DB_PATH_ENV, _DEFAULT_DB_PATH)


def _parse_month(value: str) -> tuple[int, int]:
    try:
        year_text, month_text = value.split("-", 1)
        year: int = int(year_text)
        month: int = int(month_text)
    except (AttributeError, ValueError):
        today: date = date.today()
        return today.year, today.month

    if year < 1 or month < 1 or month > 12:
        today = date.today()
        return today.year, today.month
    return year, month


# @trace -> CON-1, CON-2, REQ-6
def create_app() -> Flask:
    app: Flask = Flask(__name__)

    repository: ExpenseRepository = ExpenseRepository(_database_path())
    service: ExpenseService = ExpenseService(repository)
    controller: ExpenseController = ExpenseController(service)

    @app.get("/")
    def index() -> str:
        return controller.index()

    @app.post("/expenses")
    def create_expense() -> str:
        return controller.create(
            request.form.get("amount", ""),
            request.form.get("category", ""),
            request.form.get("date", ""),
            request.form.get("note", ""),
            bool(request.form.get("recurring")),
        )

    @app.get("/monthly")
    def monthly() -> str:
        year, month = _parse_month(request.args.get("month", ""))
        return controller.monthly(year, month)

    return app


app: Flask = create_app()
