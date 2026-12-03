'''Integration tests for the tic-tac-toe HTTP routes.'''

import html
import importlib
import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

import tictactoe.service.app as app_module
from tictactoe.domain.enums import GameResult
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.repository import GameRepository
from tictactoe.service.sqlite_store import SqliteStore

COOKIE_NAME = 'tictactoe_id'

_X_WIN_MOVES = ((0, 0), (1, 0), (0, 1), (1, 1), (0, 2))
_O_WIN_MOVES = ((0, 0), (1, 0), (0, 1), (1, 1), (2, 2), (1, 2))
_DRAW_MOVES = (
    (0, 0),
    (0, 1),
    (0, 2),
    (1, 0),
    (1, 2),
    (1, 1),
    (2, 0),
    (2, 2),
    (2, 1),
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('TICTACTOE_DB_PATH', str(tmp_path / 'tictactoe.db'))
    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


class _BoardParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = {}
        self._forms = []
        self._buttons = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form':
            self._forms.append(
                {
                    'action': attributes.get('action', ''),
                    'inputs': {},
                    'buttons': [],
                }
            )
        elif tag == 'input' and self._forms:
            form = self._forms[-1]
            name = attributes.get('name')
            if name:
                form['inputs'][name] = attributes.get('value', '')
            if attributes.get('type', '').lower() == 'submit':
                form['buttons'].append(attributes.get('value', ''))
        elif tag == 'button' and self._forms:
            self._buttons.append([])

    def handle_data(self, data):
        if self._buttons:
            self._buttons[-1].append(data)

    def handle_endtag(self, tag):
        if tag == 'button' and self._buttons and self._forms:
            text = ''.join(self._buttons.pop()).strip()
            self._forms[-1]['buttons'].append(text)
        elif tag == 'form' and self._forms:
            form = self._forms.pop()
            action = form['action'].lower()
            if 'select' not in action:
                return
            row = form['inputs'].get('row')
            col = form['inputs'].get('col')
            if row is None or col is None:
                return
            text = form['buttons'][0] if form['buttons'] else ''
            text = text.strip()
            if text in ('', chr(160), '&nbsp;', '-', 'None'):
                text = None
            self.cells[(int(row), int(col))] = text


def _extract_cells(page):
    parser = _BoardParser()
    parser.feed(page)
    return parser.cells


def _page_text(page):
    return html.unescape(re.sub(r'<[^>]+>', ' ', page))


def _use_identifier(client, identifier):
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, identifier)


def _play_moves(client, moves):
    response = None
    for row, col in moves:
        response = client.post('/select', data={'row': row, 'col': col})
        assert response.status_code == 200
    return response


def _score_value(page, label_pattern):
    match = re.search(
        rf'{label_pattern}\s*[:=]?\s*(\d+)', html.unescape(page), re.IGNORECASE
    )
    assert match is not None
    return int(match.group(1))


def _assert_score(page, x_wins, o_wins, draws):
    assert _score_value(page, r'X\s+wins?') == x_wins
    assert _score_value(page, r'O\s+wins?') == o_wins
    assert _score_value(page, r'draws?') == draws


def _assert_empty_board(page):
    cells = _extract_cells(page)
    expected_keys = {(row, col) for row in range(3) for col in range(3)}
    assert set(cells.keys()) == expected_keys
    for key in expected_keys:
        assert cells[key] is None


def _assert_cell(page, row, col, mark):
    cells = _extract_cells(page)
    assert cells[(row, col)] == mark


def _assert_turn_indicator(page, mark):
    text = _page_text(page)
    patterns = (
        rf'turn\s*[-:]?\s*{mark}\b',
        rf'{mark}\s+to\s+move',
        rf"{mark}'s\s+turn",
        rf'next\s+player\s*[-:]?\s*{mark}\b',
        rf'current\s+player\s*[-:]?\s*{mark}\b',
    )
    assert any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def _assert_no_next_player(page):
    text = _page_text(page)
    forbidden = (
        r'\bturn\b',
        r'to\s+move',
        r'next\s+player',
        r'current\s+player',
        r'\bplayer\s*[-:]?\s*[XO]\b',
    )
    for pattern in forbidden:
        assert re.search(pattern, text, re.IGNORECASE) is None


# @trace -> D-14, REQ-11, REQ-13, UC-7, class:GameController, sequence:clear-storage
def test_deleted_identifier_cookie_yields_zero_counters_and_empty_board(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _X_WIN_MOVES)

    _use_identifier(client, 'browser-b')
    response = client.post('/select', data={'row': 0, 'col': 0})
    assert response.status_code == 200

    set_cookie_headers = response.headers.get_list('set-cookie')
    assert len(set_cookie_headers) == 1
    cookie_pair = set_cookie_headers[0].split(';', 1)[0]
    name, deleted_value = cookie_pair.split('=', 1)
    assert name == COOKIE_NAME
    assert deleted_value == 'browser-b'
    client.cookies.clear()

    response = client.get('/')
    assert response.status_code == 200
    set_cookie_headers = response.headers.get_list('set-cookie')
    assert len(set_cookie_headers) == 1
    cookie_pair = set_cookie_headers[0].split(';', 1)[0]
    name, value = cookie_pair.split('=', 1)
    assert name == COOKIE_NAME
    assert value != ''
    assert value != deleted_value

    page = response.text
    _assert_score(page, 0, 0, 0)
    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')

    _use_identifier(client, 'browser-b')
    browser_b_page = client.get('/').text
    _assert_score(browser_b_page, 0, 0, 0)
    _assert_cell(browser_b_page, 0, 0, 'X')
    _assert_turn_indicator(browser_b_page, 'O')


# @trace -> D-10, D-3, REQ-5, REQ-7, UC-3, class:GameController, component:GameUI
def test_draw_shows_draw_message_without_next_player(client):
    _use_identifier(client, 'browser-a')
    response = _play_moves(client, _DRAW_MOVES)
    page = response.text

    cells = _extract_cells(page)
    assert set(cells) == {(row, col) for row in range(3) for col in range(3)}
    assert all(cell is not None for cell in cells.values())
    assert 'It is a draw!' in html.unescape(page)
    assert 'X wins!' not in html.unescape(page)
    assert 'O wins!' not in html.unescape(page)
    _assert_no_next_player(page)


# @trace -> D-13, REQ-10, REQ-12, UC-3, UC-6, class:GameRepository, sequence:resume-game
def test_index_after_draw_shows_empty_board_and_draw_score(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _DRAW_MOVES)

    page = client.get('/').text

    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')
    assert 'It is a draw!' not in html.unescape(page)
    _assert_score(page, 0, 0, 1)


# @trace -> CON-4, D-13, D-18, REQ-12, UC-6, class:GameRepository, sequence:resume-game
def test_index_after_finished_game_shows_empty_board_and_x_turn(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _X_WIN_MOVES)

    page = client.get('/').text

    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')
    assert 'X wins!' not in html.unescape(page)
    _assert_score(page, 1, 0, 0)

    response = client.post('/select', data={'row': 0, 'col': 0})
    assert response.status_code == 200
    _assert_cell(response.text, 0, 0, 'X')
    _assert_turn_indicator(response.text, 'O')


# @trace -> D-13, REQ-10, REQ-12, UC-3, UC-6, class:GameRepository, sequence:resume-game
def test_index_after_o_win_shows_empty_board_and_o_score(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _O_WIN_MOVES)

    page = client.get('/').text

    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')
    assert 'O wins!' not in html.unescape(page)
    _assert_score(page, 0, 1, 0)


# @trace -> CON-1, D-15, REQ-1, REQ-10, REQ-5, UC-1, UC-5, component:GameUI, node:Browser
def test_index_renders_board_turn_indicator_and_score_counters(client):
    _use_identifier(client, 'browser-a')
    response = client.get('/')
    assert response.status_code == 200
    page = response.text

    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')
    _assert_score(page, 0, 0, 0)
    assert _extract_cells(page)[(0, 0)] is None
    assert _score_value(page, r'X\s+wins?') == 0


# @trace -> CON-4, D-14, D-16, REQ-11, UC-6, class:GameController, node:Browser
def test_index_sets_identifier_cookie_on_first_visit(client):
    client.cookies.clear()
    response = client.get('/')
    assert response.status_code == 200

    set_cookie_headers = response.headers.get_list('set-cookie')
    assert len(set_cookie_headers) == 1

    header = set_cookie_headers[0]
    cookie_pair = header.split(';', 1)[0]
    name, value = cookie_pair.split('=', 1)

    assert name == 'tictactoe_id'
    assert re.fullmatch(r'[0-9a-f]{32}', value) is not None
    assert 'wins' not in value.lower()
    assert 'draw' not in value.lower()

    page = response.text
    lowered = page.lower()
    assert value not in page
    assert 'localstorage' not in lowered
    assert 'sessionstorage' not in lowered
    assert 'indexeddb' not in lowered


# @trace -> D-15, REQ-10, REQ-9, UC-4, class:GameController, sequence:new-game
def test_new_game_route_clears_board_and_keeps_score(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _X_WIN_MOVES)

    response = client.post('/new-game')
    assert response.status_code == 200
    page = response.text

    _assert_empty_board(page)
    _assert_turn_indicator(page, 'X')
    assert 'X wins!' not in html.unescape(page)
    assert 'New game' in html.unescape(page)
    _assert_score(page, 1, 0, 0)


# @trace -> CON-4, D-14, D-21, REQ-11, UC-5, component:GameUI, node:Browser
def test_page_markup_holds_no_client_side_storage(client, tmp_path):
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.O_WINS)
    score.record_result(GameResult.O_WINS)
    score.record_result(GameResult.DRAW)
    score.record_result(GameResult.DRAW)
    score.record_result(GameResult.DRAW)

    repository = GameRepository(
        SqliteStore(str(tmp_path / 'tictactoe.db')),
        'tictactoe.score',
        'tictactoe.game',
    )
    repository.save_score(score, 'browser-a')

    _use_identifier(client, 'browser-a')
    page = client.get('/').text
    lowered = page.lower()

    assert 'localstorage' not in lowered
    assert 'sessionstorage' not in lowered
    assert 'indexeddb' not in lowered
    _assert_score(page, 1, 2, 3)


# @trace -> D-15, REQ-3, REQ-5, UC-2, class:GameController, sequence:place-mark
def test_select_route_places_current_mark(client):
    _use_identifier(client, 'browser-a')

    response = client.post('/select', data={'row': 0, 'col': 0})
    assert response.status_code == 200
    page = response.text

    _assert_cell(page, 0, 0, 'X')
    cells = _extract_cells(page)
    for key in ((0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)):
        assert cells[key] is None
    _assert_turn_indicator(page, 'O')


# @trace -> D-11, REQ-4, REQ-5, UC-2, class:GameController, sequence:place-mark
def test_select_route_rejects_occupied_cell(client):
    _use_identifier(client, 'browser-a')
    first_response = client.post('/select', data={'row': 0, 'col': 0})
    assert first_response.status_code == 200

    response = client.post('/select', data={'row': 0, 'col': 0})
    assert response.status_code == 200
    page = response.text

    _assert_cell(page, 0, 0, 'X')
    cells = _extract_cells(page)
    for key in ((0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)):
        assert cells[key] is None
    assert 'O' not in cells.values()
    _assert_turn_indicator(page, 'O')


# @trace -> CON-4, D-14, REQ-11, UC-6, class:GameRepository, sequence:resume-game
def test_separate_identifiers_see_separate_state(client):
    _use_identifier(client, 'browser-a')
    _play_moves(client, _X_WIN_MOVES)

    response = client.post('/new-game')
    assert response.status_code == 200
    response = client.post('/select', data={'row': 0, 'col': 0})
    assert response.status_code == 200

    browser_a_page = client.get('/').text
    _assert_score(browser_a_page, 1, 0, 0)
    _assert_cell(browser_a_page, 0, 0, 'X')
    _assert_turn_indicator(browser_a_page, 'O')

    _use_identifier(client, 'browser-b')
    browser_b_page = client.get('/').text
    _assert_score(browser_b_page, 0, 0, 0)
    _assert_empty_board(browser_b_page)
    _assert_turn_indicator(browser_b_page, 'X')


# @trace -> D-10, D-3, REQ-5, REQ-6, REQ-9, UC-3, UC-4, class:GameController, component:GameUI
def test_win_shows_winner_message_and_new_game_control(client):
    _use_identifier(client, 'browser-a')
    response = _play_moves(client, _X_WIN_MOVES)
    page = response.text

    cells = _extract_cells(page)
    assert cells[(0, 0)] == 'X'
    assert cells[(0, 1)] == 'X'
    assert cells[(0, 2)] == 'X'
    assert 'X wins!' in html.unescape(page)
    _assert_no_next_player(page)
    assert 'New game' in html.unescape(page)
