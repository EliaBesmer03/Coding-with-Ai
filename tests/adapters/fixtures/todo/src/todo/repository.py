from abc import ABC, abstractmethod

from todo.model import Task


class TaskRepository(ABC):
    @abstractmethod
    def save(self, task: Task) -> int: ...

    @abstractmethod
    def get(self, task_id: int) -> Task | None: ...


class InMemoryTaskRepository(TaskRepository):
    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}
        self.__next_id = 1

    def save(self, task: Task) -> int:
        task_id = self.__next_id
        self._tasks[task_id] = task
        self.__next_id += 1
        return task_id

    def get(self, task_id: int) -> Task | None:
        return self._tasks.get(task_id)
