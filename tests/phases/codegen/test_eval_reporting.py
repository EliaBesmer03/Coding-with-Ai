from collections import Counter
from datetime import date
from pathlib import Path

from .eval.cases import CASES
from .eval.reporting import Coverage, EvalResult, write_report


def test_report_records_complete_success_evidence(tmp_path: Path) -> None:
    result = EvalResult(
        case=CASES[0],
        stage="complete",
        files=["README.md", "pyproject.toml", "src/todo/service.py"],
        dependencies=["pydantic>=2"],
        class_alignment=Coverage(3, 3),
        requirement_traces=Coverage(4, 4),
        use_case_traces=Coverage(4, 4),
        class_traces=Coverage(3, 3),
        warning_findings=["review-style (src/todo/service.py): split a long method"],
        calls=8,
        prompt_tokens=1200,
        completion_tokens=400,
        seconds=12.5,
    )

    report = write_report(
        [result],
        Counter({"provider/model": 8}),
        partial=False,
        reports=tmp_path,
        today=date(2026, 11, 5),
    )

    text = report.read_text()
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert report.name == "codegen-2026-11-05-provider-model.md"
    assert "src/todo/service.py" in text
    assert "pydantic>=2" in text
    assert "3/3 (100%)" in text
    assert "4/4 (100%)" in text
    assert "review-style" in text
    assert "8" in text
    assert "1,200 + 400" in text
    assert "12.5" in text


def test_report_preserves_partial_failure_evidence(tmp_path: Path) -> None:
    result = EvalResult(
        case=CASES[2],
        stage="writer",
        error="RuntimeError('quota exhausted')",
        error_findings=["trace-coverage (UC-4): no code realisation"],
        calls=3,
        prompt_tokens=700,
        completion_tokens=90,
        seconds=4.25,
    )

    report = write_report(
        [result],
        Counter(),
        partial=True,
        reports=tmp_path,
        today=date(2026, 11, 5),
    )

    text = report.read_text()
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert report.name == "codegen-2026-11-05-unknown-partial-group-chat.md"
    assert "writer" in text
    assert "quota exhausted" in text
    assert "trace-coverage" in text
    assert "3" in text
    assert "700 + 90" in text
    assert "4.2" in text
