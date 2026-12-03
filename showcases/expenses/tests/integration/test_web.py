import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from expenses.service import ExpenseService
from expenses.storage import ExpenseRepository


class _PageInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inputs: list[dict[str, str]] = []
        self.selects: list[dict[str, str]] = []
        self.forms: list[dict[str, str]] = []
        self.buttons: list[dict[str, str]] = []

    def _attributes(self, attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {
            name.lower(): (value if value is not None else '')
            for name, value in attrs
        }

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = self._attributes(attrs)
        if tag == 'input':
            self.inputs.append(values)
        elif tag == 'select':
            self.selects.append(values)
        elif tag == 'form':
            self.forms.append(values)
        elif tag == 'button':
            self.buttons.append(values)

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self.handle_starttag(tag, attrs)


def _inspect(html: str) -> _PageInspector:
    inspector = _PageInspector()
    inspector.feed(html)
    inspector.close()
    return inspector


def _input_named(inspector: _PageInspector, name: str) -> dict[str, str] | None:
    for entry in inspector.inputs:
        if entry.get('name') == name:
            return entry
    return None


def _monthly_section(html: str) -> str:
    match = re.search(r'action=[^>]*/monthly', html, re.IGNORECASE)
    if match:
        return html[match.start():]
    match = re.search(r'name=[^>]*month', html, re.IGNORECASE)
    if match:
        return html[match.start():]
    return html


def _service(db_path: str) -> tuple[ExpenseService, ExpenseRepository]:
    repository = ExpenseRepository(db_path)
    service = ExpenseService(repository)
    service.initialize()
    return service, repository


def _build_app(monkeypatch: pytest.MonkeyPatch, db_path: str):
    monkeypatch.setenv('EXPENSES_DB_PATH', db_path)
    monkeypatch.chdir(Path(db_path).parent)
    from expenses.web import create_app

    return create_app()


@pytest.fixture
def db_path(tmp_path) -> str:
    return str(tmp_path / 'expenses.db')


# @trace -> D-13, REQ-4, REQ-9, UC-2, class:ExpenseController, class:ExpenseRepository, sequence:view-expense-list
def test_expense_list_row_count_equals_stored_count(db_path, monkeypatch):
    service, repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    service.add_expense('12.50', 'Travel', '2024-02-20', '', False)
    service.add_expense('7.25', 'Food', '2024-03-10', '', False)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    stored = repository.find_all_newest_first()

    assert len(stored) == 3
    assert html.count('2024-01-15') == 1
    assert html.count('2024-02-20') == 1
    assert html.count('2024-03-10') == 1
    assert 'CHF 15.00' in html
    assert 'CHF 12.50' in html
    assert 'CHF 7.25' in html


# @trace -> D-15, D-22, REQ-9, UC-1, class:ExpenseController, component:WebInterface
def test_form_recurring_checkbox_unchecked_by_default(db_path, monkeypatch):
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    inspector = _inspect(html)
    recurring = _input_named(inspector, 'recurring')
    assert recurring is not None
    assert recurring.get('type', 'checkbox').lower() == 'checkbox'
    assert 'checked' not in recurring


# @trace -> CON-2, D-20, UC-2, component:WebInterface
def test_get_index_has_no_credential_fields(db_path, monkeypatch):
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    inspector = _inspect(html)
    assert all(
        entry.get('type', '').lower() != 'password' for entry in inspector.inputs
    )
    input_names = {entry.get('name', '').lower() for entry in inspector.inputs}
    assert input_names.isdisjoint({'username', 'user', 'password', 'passwd', 'login'})
    assert 'password' not in html.lower()


# @trace -> CON-2, D-17, D-20, REQ-6, UC-2, component:WebInterface
def test_get_index_shows_expenses_without_authentication(db_path, monkeypatch):
    service, _repository = _service(db_path)
    service.add_expense('12.50', 'Food', '2024-03-10', '', False)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'CHF 12.50' in html
    assert 'Food' in html
    assert '2024-03-10' in html
    inspector = _inspect(html)
    assert _input_named(inspector, 'password') is None


# @trace -> D-15, D-22, REQ-7, REQ-9, UC-3, component:WebInterface, sequence:view-monthly-totals
def test_get_monthly_grand_total_for_multiple_months(db_path, monkeypatch):
    service, _repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    service.add_expense('5.00', 'Travel', '2024-03-02', '', False)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    march_response = client.get('/monthly?month=2024-03')
    june_response = client.get('/monthly?month=2024-06')
    december_response = client.get('/monthly?month=2023-12')

    assert march_response.status_code == 200
    assert june_response.status_code == 200
    assert december_response.status_code == 200
    march_section = _monthly_section(march_response.get_data(as_text=True))
    june_section = _monthly_section(june_response.get_data(as_text=True))
    december_section = _monthly_section(december_response.get_data(as_text=True))
    assert 'CHF 20.00' in march_section
    assert 'Food' in march_section
    assert 'Travel' in march_section
    assert 'CHF 15.00' in june_section
    assert 'Food' in june_section
    assert 'Travel' not in june_section
    assert 'CHF 0.00' in december_section


# @trace -> D-22, REQ-5, REQ-9, UC-3, component:WebInterface, sequence:view-monthly-totals
def test_get_monthly_projects_recurring_into_later_months(db_path, monkeypatch):
    service, _repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    december_response = client.get('/monthly?month=2023-12')
    january_response = client.get('/monthly?month=2024-01')
    february_response = client.get('/monthly?month=2024-02')

    assert december_response.status_code == 200
    assert january_response.status_code == 200
    assert february_response.status_code == 200
    december_section = _monthly_section(december_response.get_data(as_text=True))
    january_section = _monthly_section(january_response.get_data(as_text=True))
    february_section = _monthly_section(february_response.get_data(as_text=True))
    assert 'Food' not in december_section
    assert december_section.count('CHF 0.00') == 1
    assert january_section.count('Food') == 1
    assert january_section.count('CHF 15.00') == 2
    assert february_section.count('Food') == 1
    assert february_section.count('CHF 15.00') == 2


# @trace -> CON-3, D-18, UC-2, component:WebInterface, sequence:view-expense-list
def test_index_has_no_edit_delete_or_stop_controls(db_path, monkeypatch):
    service, _repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    service.add_expense('7.25', 'Travel', '2024-02-20', '', False)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'CHF 15.00' in html
    assert 'CHF 7.25' in html
    lower = html.lower()
    for marker in ('/edit', '/delete', '/stop', 'stop recurrence', 'pause', 'end recurrence'):
        assert marker not in lower


# @trace -> CON-1, D-15, REQ-1, REQ-3, UC-1, UC-2, UC-3, class:ExpenseController, component:WebInterface
def test_index_provides_form_list_and_monthly_view(db_path, monkeypatch):
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    response = client.get('/')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    inspector = _inspect(html)
    input_names = {entry.get('name', '') for entry in inspector.inputs}
    assert {'amount', 'category', 'date', 'recurring'} <= input_names
    category_input = _input_named(inspector, 'category')
    assert category_input is not None
    assert category_input.get('type', 'text').lower() == 'text'
    assert all(select.get('name') != 'category' for select in inspector.selects)
    month_input = _input_named(inspector, 'month')
    assert month_input is not None
    assert month_input.get('type') == 'month'
    form_actions = {form.get('action', '') for form in inspector.forms}
    assert '/expenses' in form_actions
    assert '/monthly' in form_actions
    lower = html.lower()
    assert 'expense' in lower
    assert 'monthly' in lower


# @trace -> CON-3, D-18, UC-2, UC-3, class:ExpenseRepository, component:WebInterface
def test_no_edit_delete_or_stop_endpoints(db_path, monkeypatch):
    service, repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    attempts = [
        client.post('/expenses/1/edit'),
        client.post('/expenses/1/delete'),
        client.post('/expenses/1/stop'),
        client.put('/expenses/1'),
        client.delete('/expenses/1'),
    ]

    for response in attempts:
        assert response.status_code in (404, 405)
    stored = repository.find_all_newest_first()
    assert len(stored) == 1
    assert stored[0].amount.format() == 'CHF 15.00'
    assert stored[0].category.display_name() == 'Food'
    assert str(stored[0].date) == '2024-01-15'
    assert stored[0].recurring is True
    monthly_response = client.get('/monthly?month=2024-06')
    assert monthly_response.status_code == 200
    monthly_section = _monthly_section(monthly_response.get_data(as_text=True))
    assert 'Food' in monthly_section
    assert 'CHF 15.00' in monthly_section


# @trace -> D-12, D-17, REQ-6, UC-1, UC-2, UC-3, component:WebInterface, node:AppServer
def test_post_expense_persists_across_app_recreation(db_path, monkeypatch):
    first_app = _build_app(monkeypatch, db_path)
    first_client = first_app.test_client()

    non_recurring_response = first_client.post(
        '/expenses',
        data={
            'amount': '12.50',
            'category': 'Food',
            'date': '2024-03-10',
            'note': '',
        },
    )
    recurring_response = first_client.post(
        '/expenses',
        data={
            'amount': '15.00',
            'category': 'Food',
            'date': '2024-01-15',
            'note': '',
            'recurring': 'on',
        },
    )

    assert non_recurring_response.status_code == 200
    assert recurring_response.status_code == 200
    second_app = _build_app(monkeypatch, db_path)
    second_client = second_app.test_client()
    index_response = second_client.get('/')

    assert index_response.status_code == 200
    index_html = index_response.get_data(as_text=True)
    assert 'CHF 12.50' in index_html
    assert 'CHF 15.00' in index_html
    assert 'Food' in index_html
    assert '2024-03-10' in index_html
    assert '2024-01-15' in index_html
    march_response = second_client.get('/monthly?month=2024-03')
    assert march_response.status_code == 200
    march_section = _monthly_section(march_response.get_data(as_text=True))
    assert 'Food' in march_section
    assert 'CHF 27.50' in march_section


# @trace -> D-17, D-22, REQ-6, REQ-9, UC-1, UC-3, class:ExpenseRepository, component:WebInterface
def test_post_recurring_flag_survives_restart(db_path, monkeypatch):
    first_app = _build_app(monkeypatch, db_path)
    first_client = first_app.test_client()

    recurring_response = first_client.post(
        '/expenses',
        data={
            'amount': '15.00',
            'category': 'Food',
            'date': '2024-01-15',
            'note': '',
            'recurring': 'on',
        },
    )

    assert recurring_response.status_code == 200
    second_app = _build_app(monkeypatch, db_path)
    second_client = second_app.test_client()
    june_response = second_client.get('/monthly?month=2024-06')

    assert june_response.status_code == 200
    june_section = _monthly_section(june_response.get_data(as_text=True))
    assert 'Food' in june_section
    assert 'CHF 15.00' in june_section


# @trace -> CON-3, D-18, D-22, REQ-9, UC-3, component:WebInterface, sequence:view-monthly-totals
def test_recurring_expense_continues_in_later_months_and_cannot_be_stopped(db_path, monkeypatch):
    service, _repository = _service(db_path)
    service.add_expense('15.00', 'Food', '2024-01-15', '', True)
    app = _build_app(monkeypatch, db_path)
    client = app.test_client()

    attempts = [
        client.post('/expenses/1/stop'),
        client.post('/expenses/1/end'),
        client.post('/expenses/1/stop-recurrence', data={'recurring': ''}),
        client.post('/expenses/1/recurring', data={'recurring': 'off'}),
    ]

    for response in attempts:
        assert response.status_code in (404, 405)
    for month in ('2024-02', '2024-03', '2024-12'):
        monthly_response = client.get(f'/monthly?month={month}')
        assert monthly_response.status_code == 200
        monthly_section = _monthly_section(monthly_response.get_data(as_text=True))
        assert 'Food' in monthly_section
        assert 'CHF 15.00' in monthly_section
