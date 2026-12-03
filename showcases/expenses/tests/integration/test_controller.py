import re

import pytest

from expenses.controller import ExpenseController
from expenses.service import ExpenseService
from expenses.storage import ExpenseRepository


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / 'expenses.sqlite3'
    repository = ExpenseRepository(str(path))
    repository.init_schema()
    return str(path)


@pytest.fixture
def repository(db_path):
    return ExpenseRepository(db_path)


@pytest.fixture
def service(repository):
    return ExpenseService(repository)


@pytest.fixture
def controller(service):
    return ExpenseController(service)


@pytest.fixture
def flask_app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('EXPENSES_DB_PATH', str(tmp_path / 'flask.sqlite3'))
    from expenses.web import create_app

    app = create_app()
    app.config.update(TESTING=True)
    with app.test_request_context():
        yield app


# @trace -> D-22, REQ-5, REQ-9, UC-1, UC-3, class:ExpenseController, class:ExpenseRepository, sequence:view-monthly-totals
def test_create_recurring_checkbox_creates_recurring_expense(
    controller, repository, flask_app
):
    # Arrange
    # Empty database initialized by fixtures; controller uses the real service.
    # Act
    controller.create('15.00', 'Food', '2024-01-15', '', True)
    pages = [
        controller.monthly(2024, 1),
        controller.monthly(2024, 2),
        controller.monthly(2024, 3),
        controller.monthly(2024, 12),
    ]
    stored = repository.find_all_newest_first()
    # Assert
    for page in pages:
        # The full expense list contributes exactly one CHF 15.00 row.  Each
        # projected month must therefore add both its Food category total and
        # its grand total, giving exactly three occurrences on the page.
        assert page.count('CHF 15.00') == 3
    assert len(stored) == 1
    assert stored[0].recurring is True


# @trace -> D-15, REQ-1, REQ-4, UC-1, UC-2, class:ExpenseController, class:ExpenseRepository, sequence:add-expense
def test_create_renders_new_expense_in_list(controller, repository, flask_app):
    # Arrange
    before = repository.find_all_newest_first()
    assert len(before) == 0
    # Act
    page = controller.create('12.50', 'Food', '2024-03-10', '', False)
    after = repository.find_all_newest_first()
    # Assert
    assert len(after) == len(before) + 1
    assert after[0].amount.format() == 'CHF 12.50'
    assert after[0].category.display_name() == 'Food'
    assert after[0].date.isoformat() == '2024-03-10'
    assert after[0].recurring is False
    assert 'CHF 12.50' in page
    assert 'Food' in page
    assert '2024-03-10' in page


# @trace -> D-9, REQ-1, REQ-2, UC-1, class:ExpenseController, class:ValidationError, sequence:add-expense
def test_create_renders_validation_message_and_creates_nothing(
    controller, repository, flask_app
):
    # Arrange
    # Empty database initialized by fixtures.
    # Act
    empty_amount_page = controller.create('', 'Food', '2024-03-10', '', False)
    too_many_decimals_page = controller.create(
        '12.345', 'Food', '2024-03-10', '', False
    )
    stored = repository.find_all_newest_first()
    # Assert
    assert 'Amount is required.' in empty_amount_page
    assert (
        'Amount must be a positive number with at most two decimals.'
        in too_many_decimals_page
    )
    assert len(stored) == 0


# @trace -> D-13, REQ-4, UC-2, class:ExpenseController, sequence:view-expense-list
def test_index_empty_state_message(controller, flask_app):
    # Arrange
    # Empty database initialized by fixtures.
    # Act
    page = controller.index()
    # Assert
    assert re.search(r'no\s+expenses?|nothing\s+recorded|empty\s*state', page, re.IGNORECASE) is not None
    assert re.findall(r'CHF \d+\.\d{2}', page) == ['CHF 0.00']


# @trace -> D-13, REQ-2, REQ-4, UC-2, class:ExpenseController, class:Money, sequence:view-expense-list
def test_index_shows_list_with_amounts_in_chf(service, controller, flask_app):
    # Arrange
    service.add_expense('12.50', 'Food', '2024-03-10', '', False)
    # Act
    page = controller.index()
    # Assert
    assert 'CHF 12.50' in page
    assert 'Food' in page
    assert '2024-03-10' in page


# @trace -> D-14, REQ-7, REQ-9, UC-3, class:ExpenseController, sequence:view-monthly-totals
def test_monthly_changing_month_updates_grand_total(service, controller, flask_app):
    # Arrange
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    service.add_expense('5.00', 'Travel', '2024-03-02', '', False)
    # Act
    march_page = controller.monthly(2024, 3)
    june_page = controller.monthly(2024, 6)
    # Assert
    # March shows the Food list row and the Food monthly line, so CHF 15.00
    # occurs twice; CHF 5.00 appears once in the list and once in the monthly
    # line, and the grand total is CHF 20.00.
    assert march_page.count('CHF 15.00') == 2
    assert march_page.count('CHF 5.00') == 2
    assert march_page.count('CHF 20.00') == 1
    # June has the Food list row, Food monthly line and CHF 15.00 grand total;
    # the March Travel expense is absent from the June monthly projection.
    assert june_page.count('CHF 15.00') == 3
    assert june_page.count('CHF 5.00') == 1
    assert june_page.count('CHF 20.00') == 0


# @trace -> D-14, REQ-7, UC-3, class:ExpenseController, sequence:view-monthly-totals
def test_monthly_no_expenses_zero_grand_total(controller, flask_app):
    # Arrange
    # Empty database initialized by fixtures.
    # Act
    page = controller.monthly(2024, 3)
    # Assert
    assert 'CHF 0.00' in page
    assert re.findall(r'CHF \d+\.\d{2}', page) == ['CHF 0.00']


# @trace -> D-14, REQ-2, REQ-5, REQ-7, UC-3, class:ExpenseController, class:MonthlyTotals, sequence:view-monthly-totals
def test_monthly_renders_category_lines_and_grand_total(service, controller, flask_app):
    # Arrange
    service.add_expense('20.00', 'Food', '2024-03-01', '', False)
    service.add_expense('30.00', 'Food', '2024-03-15', '', False)
    service.add_expense('10.00', 'Travel', '2024-03-20', '', False)
    # Act
    page = controller.monthly(2024, 3)
    # Assert
    # The expense list contributes one CHF 10.00 Travel row.  The monthly
    # Travel category line must add exactly one more CHF 10.00 occurrence.
    assert page.count('CHF 10.00') == 2
    assert page.count('CHF 50.00') == 1
    assert page.count('CHF 60.00') == 1
