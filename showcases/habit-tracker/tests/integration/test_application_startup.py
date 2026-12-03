"""Integration tests for application start-up behaviour."""

import html
import os
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import uvicorn
from fastapi.testclient import TestClient

import habit_tracker.clock as clock_module
from habit_tracker.application import Application
from habit_tracker.clock import AppClock
from habit_tracker.model import Habit
from habit_tracker.repository import HabitRepository


class _FrozenDateTime(datetime):
    """Deterministic datetime whose now() preserves the requested time zone."""

    @classmethod
    def now(cls, tz=None):
        return cls(2024, 1, 3, 12, 0, tzinfo=tz)


class RecordingServer:
    """Stand-in for the server runner that records the app instead of opening a port."""

    def __init__(self):
        self.calls = []

    def __call__(self, app, host=None, port=None):
        self.calls.append({"app": app, "host": host, "port": port})


@pytest.fixture
def fixed_clock(monkeypatch):
    """Install a deterministic time provider without touching the real clock."""
    monkeypatch.setattr(clock_module, "datetime", _FrozenDateTime)
    return _FrozenDateTime


def _habit_row_html(page, name):
    """Return the rendered table row that contains the habit name."""
    for row in re.findall(r"<tr[^>]*>.*?</tr>", page, flags=re.DOTALL):
        if name in row:
            return row
    raise AssertionError(f"no habit row rendered for {name!r}")


def _cell_texts(row_html):
    """Return the unescaped text of every data cell in a rendered row."""
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, flags=re.DOTALL)
    return [html.unescape(re.sub(r"<[^>]+>", "", cell)).strip() for cell in cells]


# @trace -> CON-2, D-14, D-20, D-25, REQ-4, UC-6, class:Application, sequence:start-app
def test_start_defaults_time_zone_and_serves_list(monkeypatch, tmp_path, fixed_clock):
    # arrange
    monkeypatch.delenv("HABITS_TIMEZONE", raising=False)
    monkeypatch.setenv("HABITS_DB_PATH", str(tmp_path / "habits.db"))
    recorder = RecordingServer()
    monkeypatch.setattr(uvicorn, "run", recorder)

    # act
    Application().start()

    # assert
    assert len(recorder.calls) == 1
    effective_clock = AppClock.from_environment(os.environ)
    assert str(effective_clock.now().tzinfo) == "Europe/Zurich"
    app = recorder.calls[0]["app"]
    response = TestClient(app).get("/")
    page = html.unescape(response.text)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "habit" in page.lower()


# @trace -> D-14, D-20, D-25, REQ-4, UC-6, class:Application, sequence:start-app
def test_start_fails_for_empty_time_zone(monkeypatch, tmp_path, capsys):
    # arrange
    monkeypatch.setenv("HABITS_TIMEZONE", "")
    monkeypatch.setenv("HABITS_DB_PATH", str(tmp_path / "habits.db"))
    recorder = RecordingServer()
    monkeypatch.setattr(uvicorn, "run", recorder)

    # act
    with pytest.raises(SystemExit) as exc_info:
        Application().start()

    # assert
    stderr = capsys.readouterr().err
    assert exc_info.value.code != 0
    assert "HABITS_TIMEZONE" in stderr
    assert "''" in stderr
    assert recorder.calls == []


# @trace -> D-14, D-20, D-25, REQ-4, UC-6, class:Application, sequence:start-app
def test_start_fails_non_zero_and_names_invalid_time_zone(monkeypatch, tmp_path, capsys):
    # arrange
    monkeypatch.setenv("HABITS_TIMEZONE", "Europe/Nowhere")
    monkeypatch.setenv("HABITS_DB_PATH", str(tmp_path / "habits.db"))
    recorder = RecordingServer()
    monkeypatch.setattr(uvicorn, "run", recorder)

    # act
    with pytest.raises(SystemExit) as exc_info:
        Application().start()

    # assert
    stderr = capsys.readouterr().err
    assert exc_info.value.code != 0
    assert "Europe/Nowhere" in stderr
    assert recorder.calls == []


# @trace -> D-11, D-21, REQ-7, UC-1, UC-6, class:Application, class:HabitRepository, sequence:start-app
def test_start_loads_persisted_habits_before_serving_list(monkeypatch, tmp_path, fixed_clock):
    # arrange
    database_path = tmp_path / "habits.db"
    repository = HabitRepository(str(database_path))
    repository.add(
        Habit(
            0,
            "Read",
            date(2024, 1, 1),
            [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)],
        )
    )
    monkeypatch.setenv("HABITS_TIMEZONE", "Europe/Zurich")
    monkeypatch.setenv("HABITS_DB_PATH", str(database_path))
    recorder = RecordingServer()
    monkeypatch.setattr(uvicorn, "run", recorder)

    # act
    Application().start()

    # assert
    assert len(recorder.calls) == 1
    app = recorder.calls[0]["app"]
    response = TestClient(app).get("/")
    page = html.unescape(response.text)
    assert response.status_code == 200
    row = _habit_row_html(page, "Read")
    cells = _cell_texts(row)
    assert "Read" in cells
    streak_cells = [cell for cell in cells if cell.split() and cell.split()[0] == "3"]
    assert len(streak_cells) == 2
