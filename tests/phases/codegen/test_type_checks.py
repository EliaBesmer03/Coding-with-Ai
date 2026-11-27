"""P4's type check: crashes block, harmless type mismatches only warn."""

from aise.adapters.python import PythonAdapter
from aise.phases.codegen.type_checks import type_findings

from .conftest import clean_files

MODEL = """\
class Habit:
    def __init__(self, id: int) -> None:
        self.__id = id

    @property
    def id(self) -> int:
        return self.__id


class Clock:
    def today(self) -> int:
        return 1


class Repository:
    def add(self, habit: Habit) -> None:
        habit.id = 7


class Service:
    def __init__(self, repository: Repository, clock: Clock) -> None:
        self.repository = repository
"""
APP = """\
import os

from app.model import Clock, Repository, Service


def settings(environ: dict[str, str]) -> str:
    return environ.get("TZ", "UTC")


def start() -> None:
    service = Service(Clock(), Repository())
    settings(os.environ)
    service.app.run()
"""


def found(files: dict[str, str]) -> list[tuple[str, str]]:
    model = PythonAdapter().code_model(files)
    return [(item.severity, item.message) for item in type_findings(files, model)]


def test_the_walkthrough_defects_block_and_harmless_mismatches_warn() -> None:
    """The three real defects of the habit-tracker walkthrough, which only P5 found after
    several 20-minute runs: read-only id assigned, swapped arguments, missing attribute."""
    files = {"src/app/__init__.py": "", "src/app/model.py": MODEL, "src/app/main.py": APP}

    results = found(files)
    errors = [message for severity, message in results if severity == "error"]
    warnings = [message for severity, message in results if severity == "warning"]

    assert any("is read-only" in message for message in errors)
    assert any('Argument 1 to "Service"' in message for message in errors)
    assert any('has no attribute "app"' in message for message in errors)
    assert any("_Environ" in message for message in warnings)  # os.environ for a dict: harmless
    assert not any("_Environ" in message for message in errors)


def test_clean_generated_code_has_no_type_errors() -> None:
    files = clean_files()

    assert [item for item in found(files) if item[0] == "error"] == []
