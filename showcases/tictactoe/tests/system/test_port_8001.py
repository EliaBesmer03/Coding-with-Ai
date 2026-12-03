"""System tests verifying the tic-tac-toe service is served on TCP port 8001."""

from __future__ import annotations

import html
import http.cookiejar
import os
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterator

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"


class _PageCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.select_actions = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        action = attributes.get("action")
        if action is not None and action.rstrip("/").endswith("/select"):
            self.select_actions += 1
        for attribute_name in ("href", "action"):
            value = attributes.get(attribute_name)
            if value:
                self.links.append(value)


def _collect_page(page: str) -> _PageCollector:
    collector = _PageCollector()
    collector.feed(page)
    collector.close()
    return collector


def _read_log(log_path: Path) -> str:
    try:
        return log_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def _port_accepts_connection(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _wait_for_app_ready(process: subprocess.Popen, log_path: Path, port: int) -> None:
    for _ in range(200):
        if process.poll() is not None:
            raise RuntimeError(
                f"App exited before accepting connections on port {port}. Log: {_read_log(log_path)}"
            )
        output = _read_log(log_path)
        if "Uvicorn running on" in output and f":{port}" in output:
            if _port_accepts_connection(port):
                return
        time.sleep(0.05)
    raise RuntimeError(
        f"App did not accept connections on port {port}. Log: {_read_log(log_path)}"
    )


@contextmanager
def _running_app(tmp_path: Path) -> Iterator[subprocess.Popen]:
    env = os.environ.copy()
    env["TICTACTOE_DB_PATH"] = str(tmp_path / "tictactoe.db")
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(_SRC_DIR)
        if not existing_pythonpath
        else f"{_SRC_DIR}{os.pathsep}{existing_pythonpath}"
    )
    log_path = tmp_path / "app.log"
    command = ["uvicorn", "tictactoe.service.app:app", "--host", "0.0.0.0", "--port", "8001"]
    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=str(_REPO_ROOT),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        try:
            _wait_for_app_ready(process, log_path, 8001)
            yield process
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _get_page(port: int, path: str) -> tuple[int, str]:
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read().decode("utf-8")


def _try_get_page(port: int, path: str) -> tuple[int, str] | None:
    try:
        return _get_page(port, path)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except urllib.error.URLError:
        return None


def _assert_app_not_served_on(port: int) -> None:
    response = _try_get_page(port, "/")
    if response is None:
        return
    status, page = response
    collector = _collect_page(page)
    page_text = html.unescape(page).lower()
    assert not (
        status == 200
        and collector.select_actions == 9
        and ("turn" in page_text or "current player" in page_text)
    ), f"Tic-tac-toe board page is served on port {port}"


# @trace -> CON-1, CON-3, D-20, REQ-1, UC-1, component:GameService, node:AppContainer, node:Browser
def test_board_page_served_at_port_8001_and_not_8000(tmp_path: Path) -> None:
    with _running_app(tmp_path):
        status, page = _get_page(8001, "/")
        collector = _collect_page(page)
        page_text = html.unescape(page)

        assert status == 200
        assert collector.select_actions == 9
        assert "X" in page_text
        assert ("turn" in page_text.lower()) or ("current player" in page_text.lower())
        _assert_app_not_served_on(8000)


# @trace -> CON-3, D-20, REQ-1, UC-1, component:GameService, node:AppContainer, node:Browser
def test_runtime_entrypoint_and_page_forms_use_port_8001(tmp_path: Path) -> None:
    with _running_app(tmp_path):
        cookie_jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cookie_jar)
        )
        with opener.open("http://127.0.0.1:8001/", timeout=5) as response:
            status = response.status
            page = response.read().decode("utf-8")

        collector = _collect_page(page)

        assert status == 200
        assert len(collector.links) >= 1
        for reference in collector.links:
            resolved = urllib.parse.urljoin("http://127.0.0.1:8001/", reference)
            split = urllib.parse.urlsplit(resolved)
            if split.scheme in ("http", "https"):
                assert split.port == 8001
                assert split.hostname in ("127.0.0.1", "localhost")
        assert not any(":8000" in reference for reference in collector.links)
