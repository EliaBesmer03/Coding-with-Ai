"""Live P6 evaluation: stored approved inputs, the real planner/reviewer and real Docker.

All cases (ask first: API quota):
    uv run pytest -m "live and docker" tests/phases/deployment/test_eval.py -q -s

One case:
    AISE_EVAL_CASES=todo-cli \
        uv run pytest -m "live and docker" tests/phases/deployment/test_eval.py -q -s
"""

from collections import Counter
from pathlib import Path

import pytest

from .eval.harness import CASES, run_cases, selected_cases, write_report

pytestmark = [pytest.mark.live, pytest.mark.docker]


async def test_deployment_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = await run_cases(cases, tmp_path, models)
    report = write_report(results, models, partial=len(cases) < len(CASES))
    print(f"\neval report: {report}")

    for result in results:
        assert result.error is None, f"{result.case.name} at {result.stage}: {result.error}"
        assert result.calls > 0, result.case.name
        assert result.status == "passed", (result.case.name, result.stages, result.diagnoses)
        assert result.phase_status == "in_review", result.case.name
        assert result.mismatches == [], result.case.name
