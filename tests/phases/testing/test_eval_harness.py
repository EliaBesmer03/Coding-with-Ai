"""Offline exercise of the P5 eval harness, including mutation analysis."""

from collections import Counter
from pathlib import Path

import pytest

from aise.adapters import FileCoverage, TestCase, TestReport
from aise.adapters.python import PythonAdapter
from aise.core import ScriptedLLM
from aise.phases.codegen import render_pyproject
from aise.phases.design.model import model_text

from ..codegen.conftest import clean_files, todo_plan
from ..design.conftest import REQUIREMENTS, todo_model
from ..design.eval.cases import Case
from .eval.cases import EvalCase
from .eval.harness import run_case
from .eval.reporting import EvalResult, write_report
from .test_sandbox_flow import scripts

NODEIDS = [
    "tests/unit/test_service.py::test_add_task",
    "tests/integration/test_service.py::test_complete_task",
    "tests/system/test_performance.py::test_response_time",
]


def coverage_report(status: str, nodeids: list[str] | None = None) -> TestReport:
    failing = nodeids or NODEIDS
    tests = [
        TestCase(
            nodeid=nodeid,
            file=nodeid.split("::", 1)[0],
            line=1,
            outcome="failed" if status == "failed" else "passed",
            duration_s=0.01,
            message="assert False" if status == "failed" else None,
        )
        for nodeid in failing
    ]
    details = {
        path: FileCoverage(
            line_rate=1.0,
            branch_rate=1.0,
            statements_covered=10,
            statements_total=10,
            branches_covered=2,
            branches_total=2,
        )
        for path in (
            "src/todo/__init__.py",
            "src/todo/cli.py",
            "src/todo/domain.py",
            "src/todo/repository.py",
            "src/todo/service.py",
        )
    }
    return TestReport(
        status=status,
        tests=tests,
        coverage={path: 1.0 for path in details},
        duration_s=0.25,
        output_tail=status,
        coverage_details=details,
    )


class MutationAwareAdapter(PythonAdapter):
    """Pass on the approved source; fail the selected tests when the source is mutated."""

    def __init__(self, approved: dict[str, str]) -> None:
        super().__init__()
        self.approved = {path: content.encode() for path, content in approved.items()}
        self.calls: list[list[str] | None] = []

    async def run_tests(self, root, select=None, timeout_s=300, *, branch_coverage=False):
        self.calls.append(select)
        current = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted((root / "src").rglob("*"))
            if path.is_file() and path.name != ".gitkeep"
        }
        if current == self.approved:
            return coverage_report("passed")
        return coverage_report("failed", list(select or NODEIDS))


@pytest.fixture
def stored_case(tmp_path: Path) -> EvalCase:
    source_fixture = tmp_path / "fixture"
    (source_fixture / "src").mkdir(parents=True)
    for path, content in clean_files().items():
        target = source_fixture / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    (source_fixture / "pyproject.toml").write_text(render_pyproject(todo_plan()))
    (source_fixture / "code-plan.json").write_text(todo_plan().model_dump_json(indent=2))
    design_fixture = tmp_path / "design.json"
    design_fixture.write_text(model_text(todo_model()))
    source = Case(
        name="todo-cli",
        description="small: command-line todo list with JSON storage",
        requirements=REQUIREMENTS,
        note="offline harness fixture",
    )
    return EvalCase(source=source, design_fixture=design_fixture, source_fixture=source_fixture)


@pytest.mark.asyncio
async def test_harness_records_a_passing_draft_then_mutation_evidence(
    tmp_path: Path, stored_case: EvalCase
) -> None:
    models: Counter[str] = Counter()
    adapter = MutationAwareAdapter(clean_files())

    result = await run_case(
        stored_case,
        tmp_path / "run",
        models,
        llm=ScriptedLLM(scripts()),
        adapter=adapter,
    )

    assert result.error is None
    assert result.stage == "complete"
    assert isinstance(result, EvalResult)
    assert result.calls == 7
    assert models == Counter({"scripted": 7})
    assert len(result.files) == 3
    assert result.scenarios == 3
    assert result.requirement_traces.complete
    assert result.use_case_traces.complete
    assert result.final_full_run_id is not None
    assert result.line_coverage == pytest.approx(1.0)
    assert result.branch_coverage == pytest.approx(1.0)
    assert result.mutation_outcomes
    assert set(result.mutation_outcomes) == {"killed"}
    assert result.defect_proof
    assert result.findings == []
    assert adapter.calls[0] is None

    report = write_report([result], models, partial=False, reports=tmp_path / "reports")
    text = report.read_text()
    assert "| todo-cli | complete | 3 | 3 |" in text
    assert "100.0%" in text
    assert "killed" in text
    assert "controlled defect proof: yes" in text


@pytest.mark.asyncio
async def test_harness_reports_a_needs_input_draft_without_running_mutations(
    tmp_path: Path, stored_case: EvalCase
) -> None:
    from pydantic import BaseModel

    from aise.core import Completion, Message

    class Questions(BaseModel):
        questions: list[str] = ["Which timeout applies?"]

    llm = ScriptedLLM(
        [
            Completion(
                message=Message(role="assistant", content=Questions().model_dump_json()),
                model="scripted",
            )
        ]
    )

    result = await run_case(
        stored_case,
        tmp_path / "run",
        Counter(),
        llm=llm,
        adapter=MutationAwareAdapter(clean_files()),
    )

    assert result.error is None
    assert result.stage == "needs_input"
    assert not result.complete
    assert result.findings == ["Which timeout applies?"]
    assert result.mutation_outcomes == []
