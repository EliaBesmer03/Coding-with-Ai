'''System tests for playing tic-tac-toe over HTTP.'''

import http.cookiejar
import importlib
import re
import socket
import threading
import urllib.parse
import urllib.request
from html.parser import HTMLParser

import pytest
import uvicorn


class _ReadyServer(uvicorn.Server):
    def __init__(self, config, ready):
        super().__init__(config)
        self._ready = ready

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        self._ready.set()


class _Browser:
    def __init__(self, base_url):
        self._base_url = base_url
        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar)
        )

    def get(self, path='/'):
        return self._request('GET', path)

    def post_select(self, row, col):
        return self._request('POST', '/select', {'row': row, 'col': col})

    def _request(self, method, path, data=None):
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data).encode('utf-8')
        request = urllib.request.Request(self._base_url + path, data=body, method=method)
        with self._opener.open(request, timeout=10) as response:
            return response.status, response.read().decode('utf-8')


class _CellCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self._form_depth = 0
        self._button_depth = 0
        self._text_parts = []
        self.cells = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form' and attributes.get('action') == '/select':
            self._form_depth += 1
        elif tag == 'button' and self._form_depth > 0:
            self._button_depth += 1
            self._text_parts = []
        elif (
            tag == 'input'
            and self._form_depth > 0
            and attributes.get('type') == 'submit'
        ):
            self.cells.append(attributes.get('value', '').strip())

    def handle_data(self, data):
        if self._button_depth > 0:
            self._text_parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'button' and self._button_depth > 0:
            self.cells.append(''.join(self._text_parts).strip())
            self._button_depth -= 1
        elif tag == 'form' and self._form_depth > 0:
            self._form_depth -= 1


def _cell_texts(page):
    collector = _CellCollector()
    collector.feed(page)
    return collector.cells


def _find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture
def live_app(monkeypatch, tmp_path):
    monkeypatch.setenv('TICTACTOE_DB_PATH', str(tmp_path / 'tictactoe.db'))
    import tictactoe.service.app as imported_app

    app_module = importlib.reload(imported_app)
    port = _find_free_port()
    config = uvicorn.Config(
        app_module.app, host='127.0.0.1', port=port, log_level='warning'
    )
    ready = threading.Event()
    server = _ReadyServer(config, ready)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if not ready.wait(timeout=10):
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError('the test server did not start')
    yield f'http://127.0.0.1:{port}'
    server.should_exit = True
    thread.join(timeout=5)


# @trace -> D-15, D-19, REQ-10, REQ-6, REQ-8, UC-1, UC-2, UC-3, component:GameService, sequence:see-game-result
def test_full_game_declares_x_win_and_updates_score_once(live_app):
    browser = _Browser(live_app)
    status, initial_page = browser.get('/')
    assert status == 200
    assert 'X wins' in initial_page
    assert 'O wins' in initial_page
    assert 'draws' in initial_page.lower()

    moves = [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2)]
    winning_page = ''
    for row, col in moves:
        status, winning_page = browser.post_select(row, col)
        assert status == 200

    assert 'X wins!' in winning_page
    assert re.search(
        r'\b(?:current player|next player|turn)\b', winning_page, re.IGNORECASE
    ) is None

    status, extra_page = browser.post_select(2, 2)
    assert status == 200
    assert extra_page == winning_page

    status, final_page = browser.get('/')
    assert status == 200
    assert re.search(r'\bX wins\b[^0-9]*1(?!\d)', final_page) is not None
    assert re.search(r'\bO wins\b[^0-9]*0(?!\d)', final_page) is not None
    assert re.search(r'\bdraws\b[^0-9]*0(?!\d)', final_page, re.IGNORECASE) is not None


# @trace -> CON-1, D-16, REQ-1, UC-1, node:AppContainer, node:Browser
def test_game_loads_without_install_or_login(live_app):
    browser = _Browser(live_app)
    status, page = browser.get('/')
    assert status == 200
    assert _cell_texts(page) == ['', '', '', '', '', '', '', '', '']
    assert re.search(
        r'\b(?:current player|next player|turn|player)\b[^<]{0,80}\bX\b'
        r'|\bX\b[^<]{0,80}\b(?:current player|next player|turn|player)\b',
        page,
        re.IGNORECASE,
    ) is not None
    assert 'X wins' in page
    assert 'O wins' in page
    assert 'draws' in page.lower()


# @trace -> CON-4, D-14, D-16, REQ-11, UC-6, component:GameService, node:Browser
def test_second_browser_sees_separate_state(live_app):
    first = _Browser(live_app)
    second = _Browser(live_app)

    moves = [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2)]
    for row, col in moves:
        status, _ = first.post_select(row, col)
        assert status == 200

    status, first_page = first.get('/')
    assert status == 200
    assert re.search(r'\bX wins\b[^0-9]*1(?!\d)', first_page) is not None
    assert re.search(r'\bO wins\b[^0-9]*0(?!\d)', first_page) is not None
    assert re.search(r'\bdraws\b[^0-9]*0(?!\d)', first_page, re.IGNORECASE) is not None

    status, second_page = second.get('/')
    assert status == 200
    assert re.search(r'\bX wins\b[^0-9]*0(?!\d)', second_page) is not None
    assert re.search(r'\bO wins\b[^0-9]*0(?!\d)', second_page) is not None
    assert re.search(r'\bdraws\b[^0-9]*0(?!\d)', second_page, re.IGNORECASE) is not None
    assert _cell_texts(second_page) == ['', '', '', '', '', '', '', '', '']
    assert re.search(
        r'\b(?:current player|next player|turn|player)\b[^<]{0,80}\bX\b'
        r'|\bX\b[^<]{0,80}\b(?:current player|next player|turn|player)\b',
        second_page,
        re.IGNORECASE,
    ) is not None
    assert 'X wins!' not in second_page
    assert 'O wins!' not in second_page
