import html
import re
from datetime import date

from habit_tracker.controller import HabitController
from habit_tracker.model import Habit
from habit_tracker.repository import HabitRepository
from habit_tracker.service import HabitService


class _FrozenClock:
    def __init__(self, current: date) -> None:
        self.current = current

    def today(self) -> date:
        return self.current


def _make_controller(
    today: date,
    database_path: str,
    habits: list[Habit] | None = None,
) -> tuple[HabitController, HabitRepository]:
    repository = HabitRepository(database_path)
    for habit in habits or []:
        repository.add(habit)
    clock = _FrozenClock(today)
    service = HabitService(repository, clock)
    return HabitController(service, clock), repository


def _row_for(page: str, name: str) -> str:
    rows = re.findall(r'<tr.*?</tr>', page, flags=re.IGNORECASE | re.DOTALL)
    for row in rows:
        if name in row:
            return row
    return ''


def _attributes(tag: str) -> dict[str, str]:
    attributes: dict[str, str] = {}
    pattern = re.compile(
        r'''([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:\x22([^\x22]*)\x22|\x27([^\x27]*)\x27|([^\s>]+))'''
    )
    for match in pattern.finditer(tag):
        name = match.group(1).lower()
        value = match.group(2)
        if value is None:
            value = match.group(3)
        if value is None:
            value = match.group(4)
        attributes[name] = html.unescape(value or '')
    return attributes


def _cell_text(cell_html: str) -> str:
    without_tags = re.sub(r'<[^>]+>', '', cell_html)
    return html.unescape(without_tags).strip()


def _table_data(page: str) -> tuple[list[str], list[list[str]]]:
    table_match = re.search(r'<table\b.*?</table>', page, flags=re.IGNORECASE | re.DOTALL)
    if table_match is None:
        return [], []
    header: list[str] = []
    rows: list[list[str]] = []
    for row_html in re.findall(r'<tr\b.*?</tr>', table_match.group(0), flags=re.IGNORECASE | re.DOTALL):
        header_cells = re.findall(r'<th\b[^>]*>(.*?)</th>', row_html, flags=re.IGNORECASE | re.DOTALL)
        if header_cells:
            if not header:
                header = [_cell_text(cell) for cell in header_cells]
            continue
        row_cells = re.findall(r'<td\b[^>]*>(.*?)</td>', row_html, flags=re.IGNORECASE | re.DOTALL)
        if row_cells:
            rows.append([_cell_text(cell) for cell in row_cells])
    return header, rows


def _header_position(header: list[str], word: str) -> int:
    for index, label in enumerate(header):
        if word in label.lower():
            return index
    return -1


def _streak_values(page: str, habit_name: str) -> tuple[str, str]:
    header, rows = _table_data(page)
    current_index = _header_position(header, 'current')
    longest_index = _header_position(header, 'longest')
    for row in rows:
        if habit_name in row:
            if current_index == -1 or longest_index == -1:
                return '', ''
            return row[current_index], row[longest_index]
    return '', ''


def _control_snippets(page: str) -> list[str]:
    snippets = re.findall(r'<form\b[^>]*>', page, flags=re.IGNORECASE)
    snippets += re.findall(r'<input\b[^>]*>', page, flags=re.IGNORECASE)
    snippets += re.findall(
        r'<(?:button|a|select|textarea|label)\b[^>]*>.*?</(?:button|a|select|textarea|label)>',
        page,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return [snippet.lower() for snippet in snippets]


_FORBIDDEN_CONTROL_TERMS = (
    'joker',
    'skip',
    'assign',
    'timezone',
    'time zone',
    'time-zone',
    'time_zone',
    'settings',
    'preferences',
    'rename',
    'change name',
    'edit',
    'login',
    'log in',
    'sign in',
    'sign-in',
    'logout',
    'log out',
    'sign out',
    'sign-out',
    'account',
)


def _form_blocks(page: str) -> list[tuple[dict[str, str], str]]:
    blocks: list[tuple[dict[str, str], str]] = []
    for match in re.finditer(r'<form\b([^>]*)>(.*?)</form>', page, flags=re.IGNORECASE | re.DOTALL):
        blocks.append((_attributes(match.group(1)), match.group(2)))
    return blocks


def _control_has_date_attributes(control_html: str) -> bool:
    opening_end = control_html.find('>')
    opening = control_html if opening_end == -1 else control_html[: opening_end + 1]
    attributes = _attributes(opening)
    input_type = attributes.get('type', '').lower()
    if input_type in {'date', 'datetime-local', 'time', 'month', 'week'}:
        return True
    tag_match = re.match(r'<\s*([a-zA-Z0-9]+)', opening)
    tag_name = tag_match.group(1).lower() if tag_match else ''
    date_name_pattern = r'(?:^|[-_])(?:date|day|today|when|time|completed|completion)(?:$|[-_])'
    for key in ('name', 'id'):
        if re.search(date_name_pattern, attributes.get(key, '').lower()):
            return True
    if tag_name != 'button' and input_type not in {'submit', 'button', 'reset', 'image'}:
        value = attributes.get('value', '').lower()
        if re.search(r'\d{4}-\d{2}-\d{2}', value):
            return True
        if re.search(r'(?:^|[-_])(?:date|day|today|when|completed|completion)(?:$|[-_])', value):
            return True
    return False


# @trace -> D-13, D-16, REQ-2, UC-2, class:HabitController, sequence:create-habit
def test_create_duplicate_shows_visible_error_and_keeps_one_habit(tmp_path):
    # Arrange
    existing = Habit(0, 'read 20 minutes', date(2024, 1, 1), [])
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
        [existing],
    )

    # Act
    page = html.unescape(controller.create_habit('Read 20 Minutes'))

    # Assert
    assert 'Habit name already exists' in page
    assert page.lower().count('read 20 minutes') == 1
    assert len(repository.list_all()) == 1


# @trace -> D-13, D-16, REQ-2, UC-2, class:HabitController, sequence:create-habit
def test_create_empty_shows_visible_error_and_keeps_list(tmp_path):
    # Arrange
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
    )

    # Act
    page_empty = html.unescape(controller.create_habit(''))
    page_spaces = html.unescape(controller.create_habit('   '))

    # Assert
    assert 'Habit name must not be empty' in page_empty
    assert '/habits/' not in page_empty
    assert 'Habit name must not be empty' in page_spaces
    assert '/habits/' not in page_spaces
    assert len(repository.list_all()) == 0


# @trace -> D-16, D-2, REQ-1, UC-2, class:HabitController, sequence:create-habit
def test_create_habit_renders_new_habit_immediately(tmp_path):
    # Arrange
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
    )

    # Act
    page = html.unescape(controller.create_habit('read 20 minutes'))

    # Assert
    assert 'read 20 minutes' in page
    row = _row_for(page, 'read 20 minutes')
    assert row != ''
    current, longest = _streak_values(page, 'read 20 minutes')
    assert current == '0'
    assert longest == '0'
    assert len(repository.list_all()) == 1


# @trace -> D-22, REQ-10, UC-5, class:HabitController, sequence:delete-habit
def test_delete_habit_removes_row_and_keeps_other_streaks(tmp_path):
    # Arrange
    read_habit = Habit(0, 'Read', date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)])
    run_habit = Habit(0, 'Run', date(2024, 1, 3), [date(2024, 1, 3)])
    controller, repository = _make_controller(
        date(2024, 1, 3),
        str(tmp_path / 'habits.db'),
        [read_habit, run_habit],
    )
    stored_read = repository.find_by_name('Read')

    # Act
    page = html.unescape(controller.delete_habit(stored_read.id))

    # Assert
    assert 'Read' not in page
    run_row = _row_for(page, 'Run')
    assert run_row != ''
    current, longest = _streak_values(page, 'Run')
    assert current == '1'
    assert longest == '1'


# @trace -> CON-2, D-13, D-17, D-3, REQ-11, REQ-4, REQ-5, UC-1, class:HabitController, sequence:view-habits
def test_page_has_no_joker_timezone_login_or_rename_controls(tmp_path):
    # Arrange
    habit = Habit(0, 'Read', date(2024, 1, 1), [])
    controller, _ = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
        [habit],
    )

    # Act
    page = controller.show_habits()
    controls = _control_snippets(page)

    # Assert
    for control in controls:
        for term in _FORBIDDEN_CONTROL_TERMS:
            assert term not in control
        assert re.search(r'\btz\b', control) is None
    actions = [attributes.get('action', '') for attributes, _ in _form_blocks(page)]
    for action in actions:
        assert re.fullmatch(r'/habits/?|/habits/\d+/(?:tick|undo|delete)/?', action.lower()) is not None


# @trace -> D-4, D-9, REQ-5, REQ-6, UC-1, class:HabitSummary, sequence:view-habits
def test_show_habits_renders_streaks_in_habit_row(tmp_path):
    # Arrange
    habit = Habit(0, 'Read', date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)])
    controller, _ = _make_controller(
        date(2024, 1, 3),
        str(tmp_path / 'habits.db'),
        [habit],
    )

    # Act
    page = html.unescape(controller.show_habits())

    # Assert
    row = _row_for(page, 'Read')
    assert row != ''
    current, longest = _streak_values(page, 'Read')
    assert current == '3'
    assert longest == '3'


# @trace -> D-17, D-5, REQ-4, REQ-9, UC-3, class:HabitController, sequence:view-habits
def test_show_habits_renders_tick_form_without_date_input(tmp_path):
    # Arrange
    habit = Habit(0, 'Read', date(2024, 1, 1), [])
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
        [habit],
    )
    stored = repository.find_by_name('Read')

    # Act
    page = html.unescape(controller.show_habits())

    # Assert
    tick_inner = ''
    for attributes, inner in _form_blocks(page):
        if attributes.get('action', '').rstrip('/') == f'/habits/{stored.id}/tick':
            tick_inner = inner
            assert attributes.get('method', '').lower() == 'post'
            break
    assert tick_inner != ''
    controls = re.findall(r'<input\b[^>]*>', tick_inner, flags=re.IGNORECASE)
    controls += re.findall(r'<select\b[^>]*>.*?</select>', tick_inner, flags=re.IGNORECASE | re.DOTALL)
    controls += re.findall(r'<textarea\b[^>]*>.*?</textarea>', tick_inner, flags=re.IGNORECASE | re.DOTALL)
    controls += re.findall(r'<button\b[^>]*>', tick_inner, flags=re.IGNORECASE)
    for control in controls:
        assert _control_has_date_attributes(control) is False
        for option_tag in re.findall(r'<option\b[^>]*>', control, flags=re.IGNORECASE):
            assert _control_has_date_attributes(option_tag) is False
        for option_html in re.findall(r'<option\b[^>]*>(.*?)</option>', control, flags=re.IGNORECASE | re.DOTALL):
            option_text = _cell_text(option_html).lower()
            assert re.search(r'\d{4}-\d{2}-\d{2}', option_text) is None
            assert re.search(r'\b(?:today|yesterday|tomorrow)\b', option_text) is None


# @trace -> D-18, REQ-9, UC-3, class:HabitController, sequence:tick-habit
def test_tick_past_date_shows_visible_error_and_keeps_completion(tmp_path):
    # Arrange
    habit = Habit(0, 'Read', date(2024, 1, 1), [])
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
        [habit],
    )
    stored = repository.find_by_name('Read')

    # Act
    page = html.unescape(controller.tick_habit(stored.id, date(2024, 1, 9)))

    # Assert
    assert 'Only today can be ticked' in page
    stored_after = repository.find_by_name('Read')
    assert stored_after is not None
    assert stored_after.is_done_on(date(2024, 1, 9)) is False
    assert stored_after.is_done_on(date(2024, 1, 10)) is False
    assert stored_after.current_streak(date(2024, 1, 10)) == 0
    assert stored_after.longest_streak(date(2024, 1, 10)) == 0


# @trace -> D-18, REQ-8, UC-4, class:HabitController, sequence:undo-tick
def test_undo_past_date_shows_visible_error_with_escaped_apostrophe(tmp_path):
    # Arrange
    habit = Habit(0, 'Read', date(2024, 1, 1), [date(2024, 1, 9)])
    controller, repository = _make_controller(
        date(2024, 1, 10),
        str(tmp_path / 'habits.db'),
        [habit],
    )
    stored = repository.find_by_name('Read')

    # Act
    page = html.unescape(controller.undo_habit(stored.id, date(2024, 1, 9)))

    # Assert
    assert 'Only today' + chr(39) + 's tick can be undone' in page
    assert repository.find_by_name('Read').is_done_on(date(2024, 1, 9)) is True
