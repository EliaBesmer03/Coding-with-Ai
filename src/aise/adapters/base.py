"""Language-neutral adapter contract: test results (P5), deployment spec (P6), protocol."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar, Literal, Protocol

from pydantic import BaseModel, Field, field_validator

from aise.adapters.codemodel import CodeModel

Outcome = Literal["passed", "failed", "error", "skipped"]


class TestCase(BaseModel):
    __test__: ClassVar[bool] = False  # not a pytest test class

    nodeid: str  # "tests/test_tasks.py::test_add_task"
    file: str  # workspace-relative; "" when the report pointed outside the workspace
    line: int | None  # 1-based line of the test definition
    outcome: Outcome
    duration_s: float
    message: str | None = None  # assertion message / exception, truncated to 4 KB
    details: str | None = None  # traceback, truncated to 16 KB


class TestReport(BaseModel):
    __test__: ClassVar[bool] = False

    status: Literal["passed", "failed", "error", "timeout"]  # error = could not collect/run
    tests: list[TestCase]
    coverage: dict[str, float]  # workspace-relative file → line coverage 0..1
    duration_s: float
    output_tail: str  # last 8 KB of pytest output, for the UI and the LLM

    def failed(self) -> list[TestCase]:
        return [t for t in self.tests if t.outcome in ("failed", "error")]


class ProjectSpec(BaseModel):
    """What the deployment template needs to know about the developed project."""

    entrypoint: list[str] = Field(min_length=1)  # exec form, e.g. ["python", "-m", "todo.cli"]
    port: int | None = Field(default=None, ge=1, le=65535)
    dependencies: list[str] = Field(default_factory=list)
    python: str = "3.12"
    required_env: list[str] = Field(default_factory=list)

    @field_validator("entrypoint")
    @classmethod
    def _single_line_arguments(cls, entrypoint: list[str]) -> list[str]:
        if any(not arg or any(ch in arg for ch in "\n\r\x00") for arg in entrypoint):
            raise ValueError("entrypoint arguments must be non-empty single-line strings")
        return entrypoint

    @field_validator("python")
    @classmethod
    def _python_version(cls, version: str) -> str:
        if not re.fullmatch(r"3\.[0-9]{1,2}", version):
            raise ValueError(f"python must look like '3.12', not {version!r}")
        return version

    @field_validator("required_env")
    @classmethod
    def _environment_names(cls, names: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name) for name in names):
            raise ValueError(
                "environment variable names must use uppercase letters, digits and underscores"
            )
        if len(names) != len(set(names)):
            raise ValueError("required_env must not contain duplicates")
        return names


class LanguageAdapter(Protocol):
    """Everything target-language specific; phase modules only talk to this."""

    language: str

    def code_model(self, files: Mapping[str, str]) -> CodeModel: ...
    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]: ...
    async def run_tests(
        self, root: Path, select: list[str] | None = None, timeout_s: float = 300
    ) -> TestReport: ...
    def dockerfile_template(self, project: ProjectSpec) -> str: ...
