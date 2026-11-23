"""Live P5 evaluation: stored approved P2/P4 inputs, real agents and real Docker.

All cases:
    uv run pytest -m live tests/phases/testing/test_eval.py -q -s

Recover one case after an interruption:
    AISE_EVAL_CASES=todo-cli uv run pytest -m live tests/phases/testing/test_eval.py -q -s
"""

from collections import Counter
from pathlib import Path

import pytest

from .eval.cases import CASES, selected_cases
from .eval.harness import run_cases
from .eval.reporting import write_report

pytestmark = pytest.mark.live


async def test_testing_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = await run_cases(cases, tmp_path, models)

    report = write_report(results, models, partial=len(cases) < len(CASES))
    print(f"\neval report: {report}")

    for result in results:
        assert result.error is None, f"{result.case.name} at {result.stage}: {result.error}"
        assert result.stage == "complete", result.case.name
        assert result.calls > 0, result.case.name
        assert result.files, result.case.name
        assert result.scenarios > 0, result.case.name
        assert result.requirement_traces.complete, result.case.name
        assert result.use_case_traces.complete, result.case.name
        assert result.final_full_run_id is not None, result.case.name
        assert result.line_coverage is not None and result.line_coverage >= 0.80
        assert result.branch_coverage is not None and result.branch_coverage >= 0.70
        assert result.defect_proof, result.case.name
        assert not result.findings, f"{result.case.name}: {result.findings}"
