from aise.phases.codegen import CodePlan
from tests.phases.design.conftest import REQUIREMENTS, todo_model


def clean_files() -> dict[str, str]:
    return {
        "src/todo/__init__.py": '"""Todo application."""\n',
        "src/todo/domain.py": """\
from dataclasses import dataclass


# @trace -> class:Task
@dataclass(slots=True)
class Task:
    id: int
    title: str
    __done: bool = False

    # @trace -> UC-2, REQ-2
    def complete(self) -> None:
        self.__done = True
""",
        "src/todo/repository.py": """\
from todo.domain import Task


# @trace -> class:TaskRepository
class TaskRepository:
    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}

    # @trace -> UC-1, REQ-1
    def save(self, task: Task) -> None:
        self._tasks[task.id] = task

    # @trace -> UC-2, REQ-2
    def get(self, task_id: int) -> Task:
        return self._tasks[task_id]
""",
        "src/todo/service.py": """\
from todo.domain import Task
from todo.repository import TaskRepository


# @trace -> class:TaskService
class TaskService:
    def __init__(self, repository: TaskRepository) -> None:
        self._repository = repository

    # @trace -> UC-1, REQ-1
    def add(self, title: str) -> Task:
        task = Task(id=1, title=title)
        self._repository.save(task)
        return task

    # @trace -> UC-2, REQ-2
    def complete(self, task_id: int) -> None:
        task = self._repository.get(task_id)
        task.complete()
""",
        "src/todo/cli.py": """\
from todo.repository import TaskRepository
from todo.service import TaskService


def main() -> int:
    TaskService(TaskRepository())
    return 0
""",
    }


def todo_plan() -> CodePlan:
    return CodePlan.model_validate(
        {
            "package": "todo",
            "project_name": "todo",
            "runtime": {"entrypoint": ["python", "-m", "todo.cli"]},
            "script_name": "todo",
            "script_callable": "todo.cli:main",
            "units": [
                {
                    "component": "Storage",
                    "files": [
                        {
                            "path": "src/todo/__init__.py",
                            "component": "Storage",
                            "purpose": "Package root",
                            "kind": "python",
                        },
                        {
                            "path": "src/todo/domain.py",
                            "component": "Storage",
                            "purpose": "Task entity",
                            "kind": "python",
                            "design_elements": ["class:Task"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                        {
                            "path": "src/todo/repository.py",
                            "component": "Storage",
                            "purpose": "Task persistence boundary",
                            "kind": "python",
                            "design_elements": ["class:TaskRepository"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                    ],
                },
                {
                    "component": "TodoCli",
                    "depends_on": ["Storage"],
                    "files": [
                        {
                            "path": "src/todo/service.py",
                            "component": "TodoCli",
                            "purpose": "Task application service",
                            "kind": "python",
                            "design_elements": ["class:TaskService"],
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                        {
                            "path": "src/todo/cli.py",
                            "component": "TodoCli",
                            "purpose": "Thin command-line entrypoint",
                            "kind": "python",
                            "requirements": ["REQ-1", "REQ-2"],
                            "use_cases": ["UC-1", "UC-2"],
                        },
                    ],
                },
            ],
        }
    )


__all__ = ["REQUIREMENTS", "clean_files", "todo_model", "todo_plan"]
