"""Language-neutral results of running a project's tests (P5)."""

from typing import ClassVar, Literal

from pydantic import BaseModel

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
