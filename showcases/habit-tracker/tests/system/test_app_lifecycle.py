import html
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import uvicorn
from fastapi.testclient import TestClient

from habit_tracker.application import Application
from habit_tracker.clock import AppClock
from habit_tracker.controller import HabitController
from habit_tracker.repository import HabitRepository
from habit_tracker.service import HabitService


class _AppRecorder:
    def __init__(self):
        self.app = None

    def __call__(self, app, host=None, port=None):
        self.app = app


def _fixed_now_2024_01_03_1200_zurich(self):
    return datetime(2024, 1, 3, 12, 0, tzinfo=ZoneInfo("Europe/Zurich"))


def _fixed_now_2024_01_01_2359_zurich(self):
    return datetime(2024, 1, 1, 23, 59, tzinfo=ZoneInfo("Europe/Zurich"))


def _fixed_now_2024_01_02_1000_new_york(self):
    return datetime(2024, 1, 2, 10, 0, tzinfo=ZoneInfo("America/New_York"))


def _start_application(monkeypatch, database_path, time_zone_name, now_function):
    monkeypatch.setenv("HABITS_DB_PATH", str(database_path))
    monkeypatch.setenv("HABITS_TIMEZONE", time_zone_name)
    monkeypatch.setattr(AppClock, "now", now_function)
    recorder = _AppRecorder()
    monkeypatch.setattr(uvicorn, "run", recorder)
    Application().start()
    return recorder.app


def _build_controller(database_path, time_zone_name="Europe/Zurich"):
    clock = AppClock(time_zone_name, ZoneInfo(time_zone_name))
    repository = HabitRepository(str(database_path))
    repository.load()
    service = HabitService(repository, clock)
    controller = HabitController(service, clock)
    return controller, repository, service, clock


# @trace -> D-22, D-24, REQ-10, REQ-7, UC-5, class:Application, sequence:delete-habit
def test_deleted_habit_absent_after_restart(monkeypatch, tmp_path):
    database_path = tmp_path / "habits.db"
    first_app = _start_application(
        monkeypatch,
        database_path,
        "Europe/Zurich",
        _fixed_now_2024_01_03_1200_zurich,
    )
    assert first_app is not None
    client = TestClient(first_app)

    create_response = client.post("/habits", data={"name": "Read"})
    assert create_response.status_code == 200

    repository = HabitRepository(str(database_path))
    repository.load()
    habit = repository.find_by_name("Read")
    assert habit is not None

    tick_response = client.post(f"/habits/{habit.id}/tick")
    assert tick_response.status_code == 200
    delete_response = client.post(f"/habits/{habit.id}/delete")
    assert delete_response.status_code == 200

    second_app = _start_application(
        monkeypatch,
        database_path,
        "Europe/Zurich",
        _fixed_now_2024_01_03_1200_zurich,
    )
    assert second_app is not None
    page = TestClient(second_app).get("/")

    assert page.status_code == 200
    page_text = html.unescape(page.text)
    assert "Read" not in page_text
    restarted_repository = HabitRepository(str(database_path))
    assert restarted_repository.load() == []


# @trace -> D-13, D-6, REQ-11, UC-2, UC-3, UC-4, class:HabitController, sequence:create-habit
def test_habit_name_fixed_across_tick_undo_and_reload(monkeypatch, tmp_path):
    monkeypatch.setattr(AppClock, "now", _fixed_now_2024_01_03_1200_zurich)
    controller, repository, _, _ = _build_controller(tmp_path / "habits.db")

    controller.create_habit("read 20 minutes")
    habit = repository.find_by_name("read 20 minutes")
    assert habit is not None

    controller.tick_habit(habit.id, date(2024, 1, 3))
    controller.undo_habit(habit.id, date(2024, 1, 3))
    page = controller.show_habits()

    page_text = html.unescape(page)
    assert "read 20 minutes" in page_text
    assert habit.name == "read 20 minutes"


# @trace -> D-23, D-4, REQ-7, UC-1, UC-3, class:HabitController, sequence:view-habits
def test_reload_shows_same_habit_completion_and_streaks(monkeypatch, tmp_path):
    monkeypatch.setattr(AppClock, "now", _fixed_now_2024_01_03_1200_zurich)
    controller, repository, service, _ = _build_controller(tmp_path / "habits.db")

    controller.create_habit("Read")
    habit = repository.find_by_name("Read")
    assert habit is not None
    controller.tick_habit(habit.id, date(2024, 1, 3))
    client = TestClient(controller.app)

    first_response = client.get("/")
    second_response = client.get("/")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    first_text = html.unescape(first_response.text)
    second_text = html.unescape(second_response.text)
    assert second_text == first_text
    assert "Read" in second_text

    summaries = service.list_habits()
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.name == "Read"
    assert summary.done_today is True
    assert summary.current_streak == 1
    assert summary.longest_streak == 1


# @trace -> D-13, D-2, REQ-11, UC-1, class:HabitController
def test_rename_request_rejected_and_name_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(AppClock, "now", _fixed_now_2024_01_03_1200_zurich)
    controller, repository, _, _ = _build_controller(tmp_path / "habits.db")

    controller.create_habit("read 20 minutes")
    habit = repository.find_by_name("read 20 minutes")
    assert habit is not None
    client = TestClient(controller.app)

    rename_response = client.post(
        f"/habits/{habit.id}/rename",
        data={"name": "renamed habit"},
    )
    list_response = client.get("/")

    assert rename_response.status_code == 404
    assert "Not Found" in rename_response.text
    assert list_response.status_code == 200
    page_text = html.unescape(list_response.text)
    assert "read 20 minutes" in page_text
    assert "renamed habit" not in page_text

    fresh_repository = HabitRepository(str(tmp_path / "habits.db"))
    stored_habits = fresh_repository.load()
    assert len(stored_habits) == 1
    assert stored_habits[0].name == "read 20 minutes"
    assert fresh_repository.find_by_name("renamed habit") is None


# @trace -> D-11, D-21, D-24, REQ-7, UC-1, UC-3, UC-6, class:Application, sequence:start-app
def test_restart_preserves_habit_completion_and_streaks(monkeypatch, tmp_path):
    database_path = tmp_path / "habits.db"
    first_app = _start_application(
        monkeypatch,
        database_path,
        "Europe/Zurich",
        _fixed_now_2024_01_03_1200_zurich,
    )
    assert first_app is not None
    client = TestClient(first_app)

    create_response = client.post("/habits", data={"name": "Read"})
    assert create_response.status_code == 200

    repository = HabitRepository(str(database_path))
    repository.load()
    habit = repository.find_by_name("Read")
    assert habit is not None

    tick_response = client.post(f"/habits/{habit.id}/tick")
    assert tick_response.status_code == 200

    second_app = _start_application(
        monkeypatch,
        database_path,
        "Europe/Zurich",
        _fixed_now_2024_01_03_1200_zurich,
    )
    assert second_app is not None
    page = TestClient(second_app).get("/")

    assert page.status_code == 200
    page_text = html.unescape(page.text).casefold()
    assert "read" in page_text
    assert "done today" in page_text
    assert "not done today" not in page_text
    assert re.search(r"current streak[^0-9]*1", page_text) is not None
    assert re.search(r"longest streak[^0-9]*1", page_text) is not None

    restarted_repository = HabitRepository(str(database_path))
    habits = restarted_repository.load()
    assert len(habits) == 1
    assert habits[0].name == "Read"
    assert habits[0].is_done_on(date(2024, 1, 3)) is True

    clock = AppClock("Europe/Zurich", ZoneInfo("Europe/Zurich"))
    summaries = HabitService(restarted_repository, clock).list_habits()
    assert len(summaries) == 1
    assert summaries[0].done_today is True
    assert summaries[0].current_streak == 1
    assert summaries[0].longest_streak == 1


# @trace -> CON-2, D-15, D-23, REQ-7, UC-1, class:HabitController
def test_second_client_session_sees_same_list_without_login(monkeypatch, tmp_path):
    monkeypatch.setattr(AppClock, "now", _fixed_now_2024_01_03_1200_zurich)
    controller, repository, service, _ = _build_controller(tmp_path / "habits.db")

    controller.create_habit("Read")
    habit = repository.find_by_name("Read")
    assert habit is not None
    controller.tick_habit(habit.id, date(2024, 1, 3))

    first_client = TestClient(controller.app)
    second_client = TestClient(controller.app)
    first_response = first_client.get("/")
    second_response = second_client.get("/")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    first_text = html.unescape(first_response.text)
    second_text = html.unescape(second_response.text)
    assert second_text == first_text
    assert "Read" in first_text
    assert "Read" in second_text
    assert "login" not in first_text.casefold()

    summaries = service.list_habits()
    assert len(summaries) == 1
    assert summaries[0].done_today is True
    assert summaries[0].current_streak == 1
    assert summaries[0].longest_streak == 1


# @trace -> D-20, D-25, REQ-4, UC-3, UC-6, class:AppClock, sequence:start-app
def test_time_zone_change_after_restart_does_not_rewrite_dates(monkeypatch, tmp_path):
    database_path = tmp_path / "habits.db"
    first_app = _start_application(
        monkeypatch,
        database_path,
        "Europe/Zurich",
        _fixed_now_2024_01_01_2359_zurich,
    )
    assert first_app is not None
    client = TestClient(first_app)

    create_response = client.post("/habits", data={"name": "Read"})
    assert create_response.status_code == 200

    repository = HabitRepository(str(database_path))
    repository.load()
    habit = repository.find_by_name("Read")
    assert habit is not None

    tick_response = client.post(f"/habits/{habit.id}/tick")
    assert tick_response.status_code == 200

    second_app = _start_application(
        monkeypatch,
        database_path,
        "America/New_York",
        _fixed_now_2024_01_02_1000_new_york,
    )
    assert second_app is not None
    page = TestClient(second_app).get("/")

    assert page.status_code == 200
    assert "Read" in html.unescape(page.text)

    restarted_repository = HabitRepository(str(database_path))
    habits = restarted_repository.load()
    assert len(habits) == 1
    assert habits[0].name == "Read"
    assert habits[0].completions == [date(2024, 1, 1)]
    assert habits[0].is_done_on(date(2024, 1, 1)) is True
    assert habits[0].is_done_on(date(2024, 1, 2)) is False
