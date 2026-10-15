"""Use cases of the todo app."""

from __future__ import annotations

import logging

from . import util
from .model import Task
from .repository import TaskRepository
from .util import slug

log = logging.getLogger(__name__)


# @trace -> class:TaskService
class TaskService:
    max_tasks: int = 100

    def __init__(self, repo: TaskRepository) -> None:
        self.repo = repo
        self.history: list[Task] = []
        self._last: Task | None = None

    # @trace -> UC-1, REQ-1
    def add(self, title: str) -> Task:
        if not title.strip():
            raise ValueError("title must not be empty")
        task = Task(title)
        self.repo.save(task)
        self.history.append(task)
        self._last = task
        log.info("added %s", util.slug(title))
        return task

    # @trace -> UC-2
    def complete(self, task_id: int) -> Task:
        task = self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        task.complete()
        _audit(task)
        return task

    @staticmethod
    def normalise(title: str) -> str:
        return slug(title)

    @property
    def count(self) -> int:
        return len(self.history)

    async def export(self, *, done_only: bool = False) -> list[str]:
        return [t.title for t in self.history if t.done or not done_only]


def _audit(task: "Task") -> None:
    log.debug("completed %s", task.title)


def create_service(repo: TaskRepository | None = None) -> TaskService:
    from .repository import InMemoryTaskRepository

    return TaskService(repo or InMemoryTaskRepository())
