"""Live P4 evaluation using stored P2 inputs and the configured real models.

Run all showcase cases:
    uv run pytest -m live tests/phases/codegen/test_eval.py -q

Recover one or several cases after a quota reset:
    AISE_EVAL_CASES=todo-cli,group-chat uv run pytest -m live \
        tests/phases/codegen/test_eval.py -q
"""

from collections import Counter
from pathlib import Path

import pytest

from .eval.cases import CASES, selected_cases
from .eval.harness import run_case
from .eval.reporting import write_report

pytestmark = pytest.mark.live


async def test_codegen_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = [await run_case(case, tmp_path, models) for case in cases]

    # Keep evidence even when one or more hard expectations below fail.
    report = write_report(results, models, partial=len(cases) < len(CASES))
    print(f"\neval report: {report}")

    for result in results:
        assert result.design_calls == 0, result.case.name
        assert result.error is None, f"{result.case.name} at {result.stage}: {result.error}"
        assert result.stage == "complete", result.case.name
        assert result.error_findings == [], f"{result.case.name}: {result.error_findings}"
        assert not any(
            "placeholder" in item.casefold()
            for item in [*result.error_findings, *result.warning_findings]
        )
        assert result.class_alignment.complete, result.case.name
        assert result.requirement_traces.complete, result.case.name
        assert result.use_case_traces.complete, result.case.name
        assert result.class_traces.complete, result.case.name
        assert result.files, result.case.name
        assert result.calls > 0, result.case.name
