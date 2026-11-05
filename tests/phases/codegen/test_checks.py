from collections.abc import Mapping

import pytest

from aise.adapters.python import PythonAdapter
from aise.phases.codegen import CodeFinding, check_code
from aise.phases.design.model import DesignClass, Operation

from .conftest import REQUIREMENTS, todo_model, todo_plan


def clean_files() -> dict[str, str]:
    return {
        "src/todo/__init__.py": '"""Todo application."""\n',
        "src/todo/domain.py": """\
from dataclasses import dataclass


@dataclass(slots=True)
class Task:
    id: int
    title: str
    __done: bool = False

    def complete(self) -> None:
        self.__done = True
""",
        "src/todo/repository.py": """\
from todo.domain import Task


class TaskRepository:
    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}

    def save(self, task: Task) -> None:
        self._tasks[task.id] = task

    def get(self, task_id: int) -> Task:
        return self._tasks[task_id]
""",
        "src/todo/service.py": """\
from todo.domain import Task
from todo.repository import TaskRepository


class TaskService:
    def __init__(self, repository: TaskRepository) -> None:
        self._repository = repository

    def add(self, title: str) -> Task:
        task = Task(id=1, title=title)
        self._repository.save(task)
        return task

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


def findings(
    files: Mapping[str, str] | None = None, *, design_classes: list[DesignClass] | None = None
) -> list[CodeFinding]:
    sources = dict(files or clean_files())
    design = todo_model()
    if design_classes:
        design.classes.extend(design_classes)
    model = PythonAdapter().code_model(sources)
    return check_code(todo_plan(), design, REQUIREMENTS, sources, model)


def rules(found: list[CodeFinding]) -> set[str]:
    return {item.rule for item in found}


def test_quality_clean_shared_fixture_has_no_findings() -> None:
    assert findings() == []


def test_inventory_reports_parse_missing_and_unplanned_source_stably() -> None:
    files = clean_files()
    files.pop("src/todo/domain.py")
    files["src/todo/repository.py"] = "def broken(:\n"
    files["src/todo/extra.py"] = "VALUE: int = 1\n"

    found = findings(files)

    assert {"parse-error", "missing-planned-file", "unplanned-source"} <= rules(found)
    assert any(item.path == "src/todo/domain.py" for item in found)
    assert any(item.path == "src/todo/extra.py" for item in found)
    keys = [(item.path or "", item.rule, item.element or "") for item in found]
    assert keys == sorted(keys)
    assert len(found) == len({item.model_dump_json() for item in found})


@pytest.mark.parametrize(
    "body",
    [
        "pass",
        "...",
        "raise NotImplementedError",
        "return NotImplementedError()",
        '"""Not implemented yet."""',
        "# TODO: implement this\n    return 0",
        "# FIXME: implement this\n    return 0",
    ],
)
def test_quality_rejects_concrete_placeholders(body: str) -> None:
    files = clean_files()
    files["src/todo/cli.py"] = f"def main() -> int:\n    {body}\n"

    found = findings(files)

    assert "placeholder" in rules(found)
    assert any(item.path == "src/todo/cli.py" and item.element == "main" for item in found)


def test_quality_allows_placeholder_bodies_for_an_approved_interface() -> None:
    files = clean_files()
    files["src/todo/repository.py"] += """\

class Clock:
    def now(self) -> str: ...
"""
    interface = DesignClass(
        name="Clock",
        stereotype="interface",
        operations=[Operation(name="now", returns="str")],
    )

    found = findings(files, design_classes=[interface])

    assert not any(item.rule == "placeholder" and item.element == "Clock.now" for item in found)


def test_quality_requires_annotations_on_every_public_parameter_and_return() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = "def main(value):\n    return 0\n"

    found = [item for item in findings(files) if item.rule == "missing-annotation"]

    assert len(found) == 1
    assert found[0].element == "main"
    assert "value" in found[0].message
    assert "return" in found[0].message


def test_quality_rejects_wildcard_imports() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
from todo.domain import *


def main() -> int:
    return 0
"""

    found = findings(files)

    assert any(item.rule == "wildcard-import" and item.path == "src/todo/cli.py" for item in found)


def test_quality_rejects_duplicate_definitions_of_a_design_class() -> None:
    files = clean_files()
    files["src/todo/service.py"] += """\

class Task:
    value: int = 1
"""

    found = findings(files)

    assert any(item.rule == "duplicate-design-class" and item.element == "Task" for item in found)


@pytest.mark.parametrize(
    ("statement", "expected_rule"),
    [
        ('eval("1 + 1")', "unsafe-dynamic-execution"),
        ('exec("value = 1")', "unsafe-dynamic-execution"),
        ('compile("value = 1", "<generated>", "exec")', "unsafe-dynamic-execution"),
        (
            'from builtins import eval as evaluate\n    evaluate("1 + 1")',
            "unsafe-dynamic-execution",
        ),
        ('__import__("plugins")', "unsafe-dynamic-import"),
        ('importlib.import_module("plugins")', "unsafe-dynamic-import"),
        (
            'from importlib import import_module as load\n    load("plugins")',
            "unsafe-dynamic-import",
        ),
        (
            'importlib.util.spec_from_file_location("plugin", "/tmp/plugin.py")',
            "unsafe-dynamic-import",
        ),
        ('subprocess.run(["echo", "ok"], shell=True)', "unsafe-shell"),
        ('subprocess.run(["echo", "ok"], shell=1)', "unsafe-shell"),
    ],
)
def test_safety_rejects_dynamic_execution_loading_and_shells(
    statement: str, expected_rule: str
) -> None:
    files = clean_files()
    files["src/todo/cli.py"] = f"""\
import importlib
import subprocess


def main() -> int:
    {statement}
    return 0
"""

    found = findings(files)

    assert expected_rule in rules(found)


def test_safety_rejects_embedded_secret_literals() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
API_TOKEN = "sk-live-embedded-value"


def main() -> int:
    return 0
"""

    found = findings(files)

    assert any(item.rule == "embedded-secret" and item.element == "API_TOKEN" for item in found)


def test_safety_accepts_reading_a_named_secret_from_the_environment() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
import os

API_TOKEN = os.environ["API_TOKEN"]


def main() -> int:
    return 0
"""

    found = findings(files)

    assert not any(item.rule == "embedded-secret" for item in found)
