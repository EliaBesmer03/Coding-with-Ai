"""Offline checks for the stored-input P5 evaluation harness."""

import json
from collections import Counter
from pathlib import Path

import pytest

from .eval.cases import CASES, EvalCase, load_plan_from_text, selected_cases
from .eval.reporting import Coverage, EvalResult, write_report


def test_cases_reuse_the_three_stored_designs_in_canonical_order() -> None:
    assert [case.name for case in CASES] == ["todo-cli", "library-web", "group-chat"]
    assert all(case.design_fixture.is_file() for case in CASES)


def test_selected_cases_supports_filtering_and_rejects_unknown_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AISE_EVAL_CASES", raising=False)
    assert selected_cases() == CASES

    monkeypatch.setenv("AISE_EVAL_CASES", " group-chat, todo-cli ")
    assert [case.name for case in selected_cases()] == ["todo-cli", "group-chat"]

    monkeypatch.setenv("AISE_EVAL_CASES", "todo-cli,missing")
    with pytest.raises(ValueError, match="unknown AISE_EVAL_CASES: missing"):
        selected_cases()


def test_missing_p4_fixture_fails_without_generating_upstream_code(tmp_path: Path) -> None:
    case = EvalCase(
        source=CASES[0].source,
        design_fixture=CASES[0].design_fixture,
        source_fixture=tmp_path / "missing",
    )

    with pytest.raises(FileNotFoundError, match="stored P4 source fixture is missing"):
        case.load_code()


def test_stored_code_fixture_has_plan_and_source_only(tmp_path: Path) -> None:
    target = tmp_path / "todo-cli"
    (target / "src/app").mkdir(parents=True)
    (target / "src/app/__init__.py").write_text("VALUE = 1\n")
    (target / "notes.txt").write_text("ignored\n")
    plan = {
        "package": "app",
        "project_name": "app",
        "runtime": {"entrypoint": ["python", "-m", "app"]},
        "units": [
            {
                "component": "App",
                "files": [
                    {
                        "path": "src/app/__init__.py",
                        "component": "App",
                        "purpose": "Package root",
                        "kind": "python",
                    }
                ],
            }
        ],
    }
    (target / "code-plan.json").write_text(json.dumps(plan))

    loaded, files = EvalCase(CASES[0].source, CASES[0].design_fixture, target).load_code()

    assert loaded.package == "app"
    assert files == {"src/app/__init__.py": "VALUE = 1\n"}


def test_invalid_stored_code_plan_is_reported_as_a_fixture_error() -> None:
    with pytest.raises(ValueError, match="stored P4 code plan is invalid"):
        load_plan_from_text('{"package": "not valid"}')


def test_report_is_written_before_assertions_with_partial_failure_evidence(
    tmp_path: Path,
) -> None:
    result = EvalResult(case=CASES[2], stage="unreadable", error="FileNotFoundError('missing')")

    path = write_report([result], Counter(), partial=True, reports=tmp_path)

    text = path.read_text()
    assert "P5 eval: testing" in text
    assert "partial-group-chat" in path.name
    assert "FileNotFoundError" in text
    assert "No requirements, design or code-generation agent" in text


def test_coverage_labels_distinguish_missing_and_complete_evidence() -> None:
    assert Coverage().label() == "0/0 (n/a)"
    assert not Coverage().complete
    assert Coverage(2, 3).label() == "2/3 (67%)"
