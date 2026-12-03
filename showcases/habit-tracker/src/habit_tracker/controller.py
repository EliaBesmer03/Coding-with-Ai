# @trace -> class:HabitController, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, CON-1, CON-2
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from habit_tracker.clock import AppClock
from habit_tracker.service import HabitService

_TEMPLATE_DIR = Path(__file__).resolve().parent / 'templates'
_ENV = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(['html', 'xml']),
)


# @trace -> class:HabitController, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, CON-1, CON-2
class HabitController:
    __service: HabitService
    _clock: AppClock
    app: FastAPI

    # @trace -> class:HabitController, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, CON-1, CON-2
    def __init__(self, service: HabitService, clock: AppClock) -> None:
        self.__service = service
        self._clock = clock
        self.app = FastAPI(default_response_class=HTMLResponse)

        @self.app.get('/')
        def index() -> str:
            # @trace -> class:HabitController, UC-1, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11, CON-1, CON-2
            return self.show_habits()

        @self.app.post('/habits')
        def create(name: str = Form(...)) -> str:
            # @trace -> class:HabitController, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
            return self.create_habit(name)

        @self.app.post('/habits/{habit_id}/tick')
        def tick(habit_id: int) -> str:
            # @trace -> class:HabitController, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
            return self.tick_habit(habit_id, self._clock.today())

        @self.app.post('/habits/{habit_id}/undo')
        def undo(habit_id: int) -> str:
            # @trace -> class:HabitController, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
            return self.undo_habit(habit_id, self._clock.today())

        @self.app.post('/habits/{habit_id}/delete')
        def delete(habit_id: int) -> str:
            # @trace -> class:HabitController, UC-5, REQ-7, REQ-10
            return self.delete_habit(habit_id)

    # @trace -> class:HabitController, UC-1, UC-3, UC-4, UC-6, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11, CON-1, CON-2
    def show_habits(self) -> str:
        today = self._clock.today()
        habits = self.__service.list_habits()
        return self._render(habits, today)

    # @trace -> class:HabitController, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
    def create_habit(self, name: str) -> str:
        try:
            result = self.__service.create_habit(name)
        except ValueError as exc:
            return self._show_error(str(exc))
        if isinstance(result, str):
            return self._show_error(result)
        return self.show_habits()

    # @trace -> class:HabitController, UC-1, UC-3, UC-4, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def tick_habit(self, habit_id: int, completed_on: date) -> str:
        today = self._clock.today()
        if completed_on != today:
            return self._show_error('Only today can be ticked')
        try:
            result = self.__service.tick_habit(habit_id, today)
        except ValueError as exc:
            return self._show_error(str(exc))
        if isinstance(result, str):
            return self._show_error(result)
        return self.show_habits()

    # @trace -> class:HabitController, UC-1, UC-3, UC-4, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def undo_habit(self, habit_id: int, completed_on: date) -> str:
        today = self._clock.today()
        if completed_on != today:
            return self._show_error("Only today's tick can be undone")
        try:
            result = self.__service.undo_habit(habit_id, today)
        except ValueError as exc:
            return self._show_error(str(exc))
        if isinstance(result, str):
            return self._show_error(result)
        return self.show_habits()

    # @trace -> class:HabitController, UC-5, REQ-10, REQ-7
    def delete_habit(self, habit_id: int) -> str:
        try:
            result = self.__service.delete_habit(habit_id)
        except ValueError as exc:
            return self._show_error(str(exc))
        if isinstance(result, str):
            return self._show_error(result)
        return self.show_habits()

    # @trace -> class:HabitController, UC-1, UC-3, UC-4, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def _show_error(self, message: str) -> str:
        return self._render(self.__service.list_habits(), self._clock.today(), message)

    def _render(self, habits: list[Any], today: date, error: str = '') -> str:
        template = _ENV.get_template('index.html')
        return template.render(habits=habits, today=today, error=error)
