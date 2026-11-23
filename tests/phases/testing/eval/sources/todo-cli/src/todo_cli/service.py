from todo_cli.repository import JsonTaskRepository
from todo_cli.task import Task


# @trace -> class:TaskService, UC-1, REQ-1
# @trace -> class:TaskService, UC-2, REQ-2
# @trace -> class:TaskService, UC-3, REQ-3
# @trace -> class:TaskService, UC-4, REQ-4
class TaskService:
    def __init__(self, repository: JsonTaskRepository) -> None:
        self.__repository = repository

    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3, UC-4
    def add_task(self, title: str) -> int:
        tasks = self.__repository.load()
        number = max((task.number for task in tasks), default=0) + 1
        task = Task(number, title, False)
        tasks.append(task)
        self.__repository.save(tasks)
        return number

    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3, UC-4
    def list_open_tasks(self) -> list[Task]:
        tasks = self.__repository.load()
        return [task for task in tasks if not task.is_done]

    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3, UC-4
    def mark_done(self, number: int) -> None:
        tasks = self.__repository.load()
        task = self.__find_task(tasks, number)
        task.mark_done()
        self.__repository.save(tasks)

    # @trace -> REQ-1, REQ-2, REQ-3, REQ-4, UC-1, UC-2, UC-3, UC-4
    def delete_task(self, number: int) -> None:
        tasks = self.__repository.load()
        index = self.__find_task_index(tasks, number)
        del tasks[index]
        self.__repository.save(tasks)

    def __find_task(self, tasks: list[Task], number: int) -> Task:
        for task in tasks:
            if task.number == number:
                return task
        raise ValueError(f"unknown task number {number}")

    def __find_task_index(self, tasks: list[Task], number: int) -> int:
        for index, task in enumerate(tasks):
            if task.number == number:
                return index
        raise ValueError(f"unknown task number {number}")
