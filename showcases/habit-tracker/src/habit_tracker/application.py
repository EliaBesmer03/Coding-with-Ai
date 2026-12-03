# @trace -> UC-6, REQ-4, REQ-7, CON-1, CON-2
import os
import sys

import uvicorn

from habit_tracker.clock import AppClock
from habit_tracker.controller import HabitController
from habit_tracker.repository import HabitRepository
from habit_tracker.service import HabitService

_DATABASE_PATH = "habits.db"
_HOST = "0.0.0.0"
_PORT = 8000


# @trace -> class:Application, UC-6, REQ-4, REQ-7, CON-1, CON-2
class Application:
    __clock: AppClock
    __repository: HabitRepository
    __service: HabitService
    __controller: HabitController

    # @trace -> class:Application, UC-6, REQ-4, REQ-7, CON-1, CON-2
    def start(self) -> None:
        try:
            self.__clock = AppClock.from_environment(os.environ)
        except ValueError as exc:
            invalid_value = os.environ.get("HABITS_TIMEZONE", "Europe/Zurich")
            print(
                f"Invalid HABITS_TIMEZONE value: {invalid_value!r}",
                file=sys.stderr,
            )
            raise SystemExit(1) from exc

        database_path = os.environ.get("HABITS_DB_PATH", _DATABASE_PATH)
        self.__repository = HabitRepository(database_path)
        self.__repository.load()

        self.__service = HabitService(self.__repository, self.__clock)
        self.__controller = HabitController(self.__service, self.__clock)
        self.__controller.show_habits()

        uvicorn.run(self.__controller.app, host=_HOST, port=_PORT)
