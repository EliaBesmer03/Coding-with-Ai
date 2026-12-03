from __future__ import annotations

import html
import importlib
import re
from html.parser import HTMLParser
from http.cookies import SimpleCookie

from fastapi.testclient import TestClient


class _BoardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells = []
        self._in_select_form = False
        self._current_row = None
        self._current_col = None
        self._in_button = False
        self._button_text = []
        self._form_text = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form':
            self._in_select_form = attributes.get('action') == '/select'
            self._current_row = None
            self._current_col = None
            self._in_button = False
            self._button_text = []
            self._form_text = []
            return
        if not self._in_select_form:
            return
        if tag == 'input':
            name = attributes.get('name')
            value = attributes.get('value')
            if name == 'row' and value is not None:
                self._current_row = int(value)
            elif name == 'col' and value is not None:
                self._current_col = int(value)
            elif attributes.get('type') == 'submit':
                self._button_text.append(attributes.get('value', ''))
        elif tag == 'button':
            self._in_button = True
            self._button_text = []

    def handle_data(self, data):
        if not self._in_select_form:
            return
        self._form_text.append(data)
        if self._in_button:
            self._button_text.append(data)

    def handle_endtag(self, tag):
        if not self._in_select_form:
            return
        if tag == 'button':
            self._in_button = False
            return
        if tag == 'form':
            if self._current_row is not None and self._current_col is not None:
                if self._button_text:
                    text = ''.join(self._button_text)
                else:
                    text = ''.join(self._form_text)
                self.cells.append((self._current_row, self._current_col, text.strip()))
            self._in_select_form = False
            self._in_button = False


def _start_app(monkeypatch, db_path, identifier=None):
    monkeypatch.setenv('TICTACTOE_DB_PATH', str(db_path))
    module = importlib.import_module('tictactoe.service.app')
    module = importlib.reload(module)
    client = TestClient(module.app)
    if identifier is not None:
        client.cookies.set('tictactoe_id', identifier)
    return client


def _identifier_from(response):
    cookie = SimpleCookie()
    cookie.load(response.headers.get('set-cookie', ''))
    morsel = cookie.get('tictactoe_id')
    assert morsel is not None
    return morsel.value


def _page_text(response):
    unescaped = html.unescape(response.text)
    without_tags = re.sub(r'<[^>]+>', ' ', unescaped)
    return re.sub(r'\s+', ' ', without_tags).strip()


def _assert_score_counters(page_text, x_wins, o_wins, draws):
    assert re.search(r'X[\s-]*wins\s*[-:=]?\s*' + str(x_wins) + r'(?!\d)', page_text, re.I) is not None
    assert re.search(r'O[\s-]*wins\s*[-:=]?\s*' + str(o_wins) + r'(?!\d)', page_text, re.I) is not None
    assert re.search(r'draws?\s*[-:=]?\s*' + str(draws) + r'(?!\d)', page_text, re.I) is not None


def _select_cells(page_html):
    parser = _BoardParser()
    parser.feed(page_html)
    return parser.cells


def _shows_turn(page_text, mark):
    patterns = (
        r'(?i)(?:turn|current\s+player|next\s+player|player)\s*:?\s*' + mark + r'\b',
        r'(?i)\b' + mark + r'\b\s*(?:turn|to\s+move)',
    )
    for pattern in patterns:
        if re.search(pattern, page_text) is not None:
            return True
    return False


def test_score_survives_service_restart(monkeypatch, tmp_path):
    # @trace -> CON-4, D-14, D-16, REQ-10, REQ-11, UC-5, UC-6, class:SqliteStore, node:AppContainer
    db_path = tmp_path / 'data' / 'tictactoe.db'
    client = _start_app(monkeypatch, db_path)
    first_page = client.get('/')
    assert first_page.status_code == 200
    identifier = _identifier_from(first_page)

    for row, col in ((0, 0), (1, 0), (0, 1), (1, 1), (0, 2)):
        move_page = client.post('/select', data={'row': str(row), 'col': str(col)})
        assert move_page.status_code == 200

    _assert_score_counters(_page_text(move_page), 1, 0, 0)
    client.close()

    restarted = _start_app(monkeypatch, db_path, identifier)
    reloaded_page = restarted.get('/')
    assert reloaded_page.status_code == 200
    _assert_score_counters(_page_text(reloaded_page), 1, 0, 0)
    restarted.close()


def test_unfinished_game_survives_service_restart(monkeypatch, tmp_path):
    # @trace -> D-14, REQ-11, REQ-2, UC-6, class:GameRepository, node:AppContainer, sequence:resume-game
    db_path = tmp_path / 'data' / 'tictactoe.db'
    client = _start_app(monkeypatch, db_path)
    first_page = client.get('/')
    assert first_page.status_code == 200
    identifier = _identifier_from(first_page)

    move_page = client.post('/select', data={'row': '0', 'col': '0'})
    assert move_page.status_code == 200
    client.close()

    restarted = _start_app(monkeypatch, db_path, identifier)
    reloaded_page = restarted.get('/')
    assert reloaded_page.status_code == 200
    page_text = _page_text(reloaded_page)
    assert _shows_turn(page_text, 'O') is True

    cells = _select_cells(reloaded_page.text)
    assert len(cells) == 9
    cell_map = {(row, col): text for row, col, text in cells}
    assert cell_map[(0, 0)] == 'X'
    empty_cells = [text for position, text in cell_map.items() if position != (0, 0)]
    assert len(empty_cells) == 8
    assert all(text == '' for text in empty_cells)
    restarted.close()
