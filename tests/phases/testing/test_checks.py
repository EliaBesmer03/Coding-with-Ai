from datetime import UTC, datetime
from pathlib import Path

import pytest

from aise.adapters import FileCoverage, TestCase, TestReport
from aise.phases.testing import (
    CompletedExecution,
    ExecutionError,
    RunEvidence,
    aggregate_coverage,
    canonical_sha256,
    check_test_files,
    check_test_run,
)
from aise.phases.testing.checks import (
    ADVISORY_TEST_RULES,
)
from aise.store import ArtifactKind
from aise.store.trace import TraceIndex, TraceIssue, TraceRef

from .conftest import approved_inputs, valid_plan


def source_plan():
    *_, code, expected = approved_inputs()
    plan = valid_plan(expected)
    plan.scenarios[0].target_file = "tests/unit/test_service.py"
    plan.scenarios[1].target_file = "tests/integration/test_service.py"
    plan.scenarios[1].design_refs = ["sequence:complete-task", "class:TaskService"]
    plan.scenarios[2].level = "system"
    plan.scenarios[2].target_file = "tests/system/test_performance.py"
    return plan, code


def approved_trace() -> TraceIndex:
    definitions = {
        trace_id: TraceRef(
            path="requirements.md"
            if trace_id.startswith(("REQ", "NFR"))
            else "design/use-case.mmd",
            kind=(
                ArtifactKind.REQUIREMENTS
                if trace_id.startswith(("REQ", "NFR"))
                else ArtifactKind.DIAGRAM
            ),
            element=trace_id if trace_id.startswith(("REQ", "NFR")) else f"use-case:{trace_id}",
            line=1,
            ids=[],
        )
        for trace_id in ("REQ-1", "REQ-2", "NFR-1", "UC-1", "UC-2")
    }
    refs = [
        TraceRef(
            path="design/sequence-add-task.mmd",
            kind=ArtifactKind.DIAGRAM,
            element="sequence:add-task",
            line=1,
            ids=["UC-1"],
        ),
        TraceRef(
            path="design/sequence-complete-task.mmd",
            kind=ArtifactKind.DIAGRAM,
            element="sequence:complete-task",
            line=1,
            ids=["UC-2"],
        ),
        TraceRef(
            path="design/class.mmd",
            kind=ArtifactKind.DIAGRAM,
            element="class:TaskService",
            line=1,
            ids=["REQ-1", "REQ-2"],
        ),
    ]
    return TraceIndex(refs=refs, definitions=definitions, issues=[])


def clean_test_files() -> dict[str, str]:
    return {
        "tests/unit/test_service.py": """\
from todo.repository import TaskRepository
from todo.service import TaskService


# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task() -> None:
    repository = TaskRepository()
    service = TaskService(repository)
    task = service.add("Buy milk")
    assert task.title == "Buy milk"
    assert repository.get(task.id) == task
""",
        "tests/integration/test_service.py": """\
from todo.repository import TaskRepository
from todo.service import TaskService


# @trace -> REQ-2, UC-2, sequence:complete-task, class:TaskService
def test_complete_task() -> None:
    service = TaskService(TaskRepository())
    task = service.add("Buy milk")
    service.complete(task.id)
    assert task.title == "Buy milk"
""",
        "tests/system/test_performance.py": """\
# @trace -> NFR-1
def test_response_time(service, clock) -> None:
    clock.start()
    service.add("Buy milk")
    elapsed_seconds = clock.elapsed()
    assert elapsed_seconds < 1.0
""",
    }


def checked(files=None, *, trace=None):
    plan, code = source_plan()
    return check_test_files(
        plan,
        files or clean_test_files(),
        trace or approved_trace(),
        code,
    )


def completed_run(
    *,
    status: str = "passed",
    kind: str = "full",
    selected: list[str] | None = None,
) -> tuple[object, object, RunEvidence]:
    plan, code = source_plan()
    tests = [
        TestCase(
            nodeid=f"{item.target_file}::{item.test_name}",
            file=item.target_file,
            line=1,
            outcome="passed",
            duration_s=0.01,
        )
        for item in plan.scenarios
        if item.automated
    ]
    details = {
        module.path: FileCoverage(
            line_rate=1.0,
            branch_rate=1.0,
            statements_covered=10,
            statements_total=10,
            branches_covered=2,
            branches_total=2,
        )
        for module in code.modules
    }
    report = TestReport(
        status=status,
        tests=tests,
        coverage={path: 1.0 for path in details},
        coverage_details=details,
        duration_s=0.1,
        output_tail=status,
    )
    run = RunEvidence.model_validate(
        {
            "id": "RUN-1",
            "kind": kind,
            "selected_nodeids": selected or [],
            "started_at": datetime(2026, 11, 6, tzinfo=UTC),
            "finished_at": datetime(2026, 11, 6, 0, 0, 1, tzinfo=UTC),
            "plan_sha256": canonical_sha256(plan),
            "source_sha256": plan.inputs.source_sha256,
            "tests_sha256": "a" * 64,
            "source_commit_sha": "1" * 40,
            "execution": CompletedExecution(report=report),
        }
    )
    return plan, code, run


def report_findings(run: RunEvidence, **updates):
    plan, code = source_plan()
    run = run.model_copy(update=updates)
    return check_test_run(
        plan,
        run,
        code,
        expected_plan_sha256=canonical_sha256(plan),
        expected_tests_sha256="a" * 64,
        expected_source_commit_sha="1" * 40,
    )


def test_report_and_count_backed_coverage_pass_complete_current_validation() -> None:
    plan, code, run = completed_run()

    found = check_test_run(
        plan,
        run,
        code,
        expected_plan_sha256=canonical_sha256(plan),
        expected_tests_sha256="a" * 64,
        expected_source_commit_sha="1" * 40,
    )

    assert found == []


def test_aggregate_coverage_sums_counts_and_handles_zero_totals() -> None:
    report = TestReport(
        status="passed",
        tests=[],
        coverage={},
        duration_s=0,
        output_tail="passed",
        coverage_details={
            "src/a.py": FileCoverage(
                line_rate=0.5,
                branch_rate=0.5,
                statements_covered=1,
                statements_total=2,
                branches_covered=1,
                branches_total=2,
            ),
            "src/b.py": FileCoverage(
                line_rate=0.9,
                branch_rate=0.9,
                statements_covered=90,
                statements_total=100,
                branches_covered=9,
                branches_total=10,
            ),
        },
    )

    summary = aggregate_coverage(report)

    assert summary.line_rate == pytest.approx(91 / 102)
    assert summary.branch_rate == pytest.approx(10 / 12)
    empty = aggregate_coverage(report.model_copy(update={"coverage_details": {}}))
    assert empty.line_rate == 0 and empty.branch_rate is None


def test_report_rejects_missing_counts_legacy_mismatch_and_missing_branch_counts() -> None:
    _, code, run = completed_run()
    report = run.execution.report
    first_path = code.modules[0].path
    missing = report.model_copy(update={"coverage_details": {}})
    mismatched = report.model_copy(update={"coverage": {first_path: 0.25}})
    no_branches = report.model_copy(
        update={
            "coverage_details": {
                **report.coverage_details,
                first_path: FileCoverage(
                    line_rate=1.0,
                    statements_covered=10,
                    statements_total=10,
                ),
            }
        }
    )

    missing_rules = {
        item.rule for item in report_findings(run, execution=CompletedExecution(report=missing))
    }
    mismatch_rules = {
        item.rule for item in report_findings(run, execution=CompletedExecution(report=mismatched))
    }
    branch_rules = {
        item.rule for item in report_findings(run, execution=CompletedExecution(report=no_branches))
    }

    assert "missing-coverage-details" in missing_rules
    assert "coverage-rate-mismatch" in mismatch_rules
    assert "missing-branch-coverage" in branch_rules


def test_report_rejects_nonfinite_rates_and_unsafe_coverage_paths_without_crashing() -> None:
    _, _, run = completed_run()
    report = run.execution.report
    detail = next(iter(report.coverage_details.values()))
    invalid = report.model_copy(
        update={
            "coverage": {"../secret.py": float("nan")},
            "coverage_details": {"../secret.py": detail},
        }
    )

    rules = {
        item.rule for item in report_findings(run, execution=CompletedExecution(report=invalid))
    }

    assert rules >= {"unsafe-coverage-path", "coverage-rate-mismatch"}


def test_report_warns_without_failing_when_aggregate_targets_are_met() -> None:
    plan, _, run = completed_run()
    report = run.execution.report
    first_path = next(iter(report.coverage_details))
    partial = report.model_copy(
        update={
            "coverage_details": {
                **report.coverage_details,
                first_path: FileCoverage(
                    line_rate=0.1,
                    branch_rate=0.1,
                    statements_covered=1,
                    statements_total=10,
                    branches_covered=1,
                    branches_total=10,
                ),
            },
            "coverage": {
                **report.coverage,
                first_path: 0.1,
            },
        }
    )

    found = check_test_run(
        plan.model_copy(update={"line_coverage_target": 0.99, "branch_coverage_target": 0.99}),
        run.model_copy(update={"execution": CompletedExecution(report=partial)}),
        source_plan()[1],
        expected_plan_sha256=canonical_sha256(plan),
        expected_tests_sha256="a" * 64,
        expected_source_commit_sha="1" * 40,
    )

    rules = {item.rule for item in found}
    assert "line-coverage-target" in rules
    assert "branch-coverage-target" in rules
    assert all(item.severity == "warning" for item in found)


def test_report_rejects_a_legacy_rate_without_count_backed_detail() -> None:
    plan, code, run = completed_run()
    report = run.execution.report.model_copy(
        update={"coverage": {**run.execution.report.coverage, "src/extra.py": 1.0}}
    )

    found = check_test_run(
        plan,
        run.model_copy(update={"execution": CompletedExecution(report=report)}),
        code,
        expected_plan_sha256=canonical_sha256(plan),
        expected_tests_sha256="a" * 64,
        expected_source_commit_sha="1" * 40,
    )

    assert any(
        item.rule == "coverage-rate-mismatch" and item.path == "src/extra.py" for item in found
    )


def test_typed_execution_error_is_preserved_without_fabricating_a_report() -> None:
    plan, code, run = completed_run()
    failed = run.model_copy(
        update={
            "execution": ExecutionError(
                stage="daemon",
                error_type="SandboxUnavailableError",
                message="Docker is unavailable",
                recovery="Start Docker Desktop and retry.",
            )
        }
    )

    found = check_test_run(
        plan,
        failed,
        code,
        expected_plan_sha256=canonical_sha256(plan),
        expected_tests_sha256="a" * 64,
        expected_source_commit_sha="1" * 40,
    )

    assert found == []
    assert failed.execution.kind == "execution_error"
    assert failed.execution.stage == "daemon"
    assert failed.execution.message == "Docker is unavailable"


def test_report_rejects_collection_status_and_untrusted_text_or_paths() -> None:
    _, _, run = completed_run()
    report = run.execution.report
    bad_case = report.tests[0].model_copy(
        update={"nodeid": "../escape.py::test_x", "file": "../escape.py", "message": "x" * 4097}
    )
    invalid = report.model_copy(
        update={
            "status": "passed",
            "tests": [bad_case, *report.tests[1:]],
            "output_tail": "x" * 8193,
        }
    )

    rules = {
        item.rule for item in report_findings(run, execution=CompletedExecution(report=invalid))
    }

    assert rules >= {"invalid-nodeid", "unsafe-report-path", "report-text-limit", "missing-result"}


def test_selected_report_matches_only_requested_nodeids_and_is_never_final_by_itself() -> None:
    plan, code, full = completed_run()
    selected_id = full.execution.report.tests[0].nodeid
    selected_report = full.execution.report.model_copy(
        update={"tests": [full.execution.report.tests[0]]}
    )
    selected = full.model_copy(
        update={
            "kind": "selected",
            "selected_nodeids": [selected_id],
            "execution": CompletedExecution(report=selected_report),
        }
    )

    assert (
        check_test_run(
            plan,
            selected,
            code,
            expected_plan_sha256=canonical_sha256(plan),
            expected_tests_sha256="a" * 64,
            expected_source_commit_sha="1" * 40,
        )
        == []
    )
    wrong = selected.model_copy(update={"selected_nodeids": ["tests/unit/test_missing.py::test_x"]})
    assert any(item.rule == "selected-result-mismatch" for item in report_findings(wrong))


def test_stale_fingerprints_and_source_commit_cannot_be_current_evidence() -> None:
    _, _, run = completed_run()

    found = report_findings(
        run,
        plan_sha256="b" * 64,
        source_sha256="c" * 64,
        tests_sha256="d" * 64,
        source_commit_sha="2" * 40,
    )

    assert {item.rule for item in found} >= {
        "stale-plan",
        "stale-source",
        "stale-tests",
        "stale-source-commit",
    }


def test_clean_unit_integration_and_system_suite_passes_static_checks() -> None:
    assert checked() == []


def test_missing_duplicate_and_unplanned_tests_are_reported_exactly() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = files["tests/unit/test_service.py"].replace(
        "def test_add_task", "def test_unplanned"
    )
    files["tests/integration/test_service.py"] += "\ndef test_complete_task():\n    assert 1 == 1\n"

    found = checked(files)

    assert {item.rule for item in found} >= {
        "missing-test",
        "unplanned-test",
        "duplicate-test",
    }


def test_required_trace_tags_and_unknown_trace_ids_are_errors() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = files["tests/unit/test_service.py"].replace(
        "REQ-1, UC-1, sequence:add-task, class:TaskService",
        "REQ-404",
    )

    found = checked(files)

    assert {item.rule for item in found} >= {"missing-test-trace", "trace-dangling"}


def test_approved_trace_issues_are_not_silently_ignored() -> None:
    trace = approved_trace()
    trace.issues.append(TraceIssue(path="design/class.mmd", line=4, message="bad trace"))

    found = checked(trace=trace)

    assert any(item.rule == "trace-tag" and item.path == "design/class.mmd" for item in found)


def test_deployment_evidence_quoting_trace_tags_does_not_block_p5() -> None:
    """Found in the expenses walkthrough: the P6 report stores probe bodies, and an HTML page
    with `<!-- @trace -> ... -->` cut off mid-line was read as a broken trace declaration.
    Every later P5 plan then asked the developer to fix aise's own evidence file."""
    trace = approved_trace()
    trace.issues.append(
        TraceIssue(path="deploy/aise-deploy-report.json", line=186, message="bad trace")
    )

    found = checked(trace=trace)

    assert not any(item.path == "deploy/aise-deploy-report.json" for item in found)


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ("pass", "placeholder"),
        ("...", "placeholder"),
        ("raise NotImplementedError", "placeholder"),
        ("value = 1  # TODO verify this", "placeholder"),
        ("service.add('x')", "missing-assertion"),
        ("assert True", "weak-assertion"),
        ("assert False", "weak-assertion"),
        ("assert result", "weak-assertion"),
        ("assert result == result", "weak-assertion"),
        ("return NotImplementedError()", "placeholder"),
    ],
)
def test_placeholders_and_weak_or_missing_assertions_are_errors(body: str, rule: str) -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
        "def test_add_task():\n"
        f"    {body}\n"
    )

    found = checked(files)

    assert any(item.rule == rule and item.path == "tests/unit/test_service.py" for item in found)


@pytest.mark.parametrize(
    "decorator",
    [
        "@pytest.mark.skip(reason='later')",
        "@pytest.mark.skipif(True, reason='later')",
        "@pytest.mark.xfail(reason='later')",
    ],
)
def test_skip_and_xfail_markers_are_errors(decorator: str) -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = files["tests/unit/test_service.py"].replace(
        "def test_add_task", f"{decorator}\ndef test_add_task"
    )

    assert any(item.rule == "test-weakening" for item in checked(files))


def test_runtime_skip_and_broad_expected_exception_are_errors() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = """\
import pytest

# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task():
    pytest.skip("later")
    with pytest.raises(Exception):
        raise ValueError("x")
"""

    found = checked(files)

    assert {item.rule for item in found} >= {"test-weakening", "broad-exception"}


@pytest.mark.parametrize(
    "source",
    [
        "try:\n        service.add('x')\n    except Exception:\n        pass",
        "try:\n        service.add('x')\n    except:\n        return",
        "try:\n        service.add('x')\n    except BaseException:\n        assert True",
    ],
)
def test_broad_exception_handlers_are_errors(source: str) -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
        "def test_add_task():\n"
        "    service = object()\n"
        f"    {source}\n"
        "    assert service is not None\n"
    )

    assert any(item.rule == "broad-exception" for item in checked(files))


@pytest.mark.parametrize("call", ["time.time()", "datetime.now()", "random.random()", "uuid4()"])
def test_uncontrolled_time_randomness_and_ids_are_errors(call: str) -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
        "def test_add_task():\n"
        f"    value = {call}\n"
        "    assert value == 1\n"
    )

    assert any(item.rule == "nondeterminism" for item in checked(files))


def test_parametrize_requires_explicit_safe_ascii_ids() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = """\
import pytest

# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
@pytest.mark.parametrize("title", ["a", "b"], ids=["safe", "not safe!"])
def test_add_task(title):
    assert title in {"a", "b"}
"""

    assert any(item.rule == "unsafe-param-id" for item in checked(files))


def test_snapshots_copied_from_current_output_are_errors() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = """\
# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task(service):
    expected = service.export()
    assert service.export() == expected
"""

    [finding] = [item for item in checked(files) if item.rule == "unsourced-snapshot"]
    assert "test_add_task" in finding.message
    assert "service.export" in finding.message
    assert "literal oracle expectation" in finding.message


def test_private_attributes_on_standard_library_modules_are_not_product_internals() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] += (
        "\nimport ssl\n"
        "\ndef test_ssl_context():\n"
        "    assert ssl._create_unverified_context() is not None\n"
    )

    found = checked(files)

    assert not [item for item in found if item.rule == "private-api"]


def test_product_edits_private_api_and_dynamic_tests_are_refused() -> None:
    files = clean_test_files()
    files["src/todo/service.py"] = "VALUE = 1\n"
    files["tests/unit/test_service.py"] += (
        "\ntest_generated = lambda: True\n"
        "\ndef test_private(service):\n    assert service._secret == 1\n"
    )

    found = checked(files)

    assert {item.rule for item in found} >= {
        "unsafe-edit-path",
        "dynamic-test",
        "unplanned-test",
        "private-api",
    }


def test_fixture_placeholders_mutable_globals_and_internal_mocking_are_errors() -> None:
    files = clean_test_files()
    files["tests/conftest.py"] = """\
from unittest.mock import patch

SHARED = []

@patch("todo.service.TaskService.add")
def incomplete_fixture(mock_add):
    pass
"""

    found = checked(files)

    assert {item.rule for item in found} >= {"placeholder", "shared-state", "over-mocking"}


def test_reserved_metadata_third_party_imports_and_dynamic_execution_are_refused() -> None:
    files = clean_test_files()
    files["tests/aise-report.json"] = "{}\n"
    files["tests/unit/test_service.py"] = """\
import requests

# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task():
    value = eval("1 + 1")
    assert value == 2
"""

    found = checked(files)

    assert {item.rule for item in found} >= {
        "unsafe-edit-path",
        "unapproved-import",
        "unsafe-test-call",
    }


def test_declared_dependencies_may_be_imported_but_undeclared_ones_may_not() -> None:
    plan, code = source_plan()
    files = clean_test_files()
    files["tests/integration/test_web.py"] = """\
import flask
import selenium

# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task():
    assert flask is not None
"""

    found = check_test_files(
        plan,
        files,
        approved_trace(),
        code,
        allowed_imports=frozenset({"flask"}),
    )

    unapproved = [item for item in found if item.rule == "unapproved-import"]
    assert len(unapproved) == 1
    assert "selenium" in unapproved[0].message


def test_unused_monkeypatch_parameter_does_not_hide_nondeterminism() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = """\
# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task(monkeypatch):
    value = time.time()
    assert value == 1
"""

    assert any(item.rule == "nondeterminism" for item in checked(files))


def test_stale_code_target_is_reported_against_the_approved_code_model() -> None:
    plan, code = source_plan()
    plan.scenarios[0].code_targets[0].element = "TaskService.missing"

    found = check_test_files(plan, clean_test_files(), approved_trace(), code)

    assert any(item.rule == "unknown-code-target" for item in found)


def test_static_checks_never_import_or_execute_test_source(tmp_path: Path) -> None:
    marker = tmp_path / "executed.txt"
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        f"open({str(marker)!r}, 'w').write('ran')\n" + files["tests/unit/test_service.py"]
    )

    found = checked(files)

    assert not marker.exists()
    assert any(item.rule == "module-side-effect" for item in found)


def test_shared_state_names_the_variable_and_the_immutable_alternative() -> None:
    """Found in the expenses walkthrough: the editor kept `_VOID_TAGS = {...}` through its one
    repair because the finding did not say which module statement was meant."""
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "_VOID_TAGS = {'br', 'hr'}\n" + files["tests/unit/test_service.py"]
    )

    found = [item for item in checked(files) if item.rule == "shared-state"]

    assert len(found) == 1
    assert "_VOID_TAGS" in found[0].message and "line 1" in found[0].message
    assert "frozenset" in found[0].message


def test_immutable_module_constants_are_not_shared_state() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "_VOID_TAGS = frozenset({'br', 'hr'})\n_NAMES = ('a', 'b')\n"
        + files["tests/unit/test_service.py"]
    )

    found = {item.rule for item in checked(files) if item.path == "tests/unit/test_service.py"}

    assert not found & {"shared-state", "module-side-effect"}


def test_constant_values_from_the_standard_library_are_not_side_effects() -> None:
    """Found in the habit-tracker walkthrough: `_ZURICH = ZoneInfo("Europe/Zurich")` stopped
    P5 as 'computes a value by calling code at import time', and the finding did not say
    which line, so the one repair left it. Pure value constructors over constants are fine."""
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "from datetime import date, timedelta\n"
        "from zoneinfo import ZoneInfo\n"
        "_ZURICH = ZoneInfo('Europe/Zurich')\n"
        "_START = date(2024, 1, 1)\n"
        "_DAY = timedelta(days=1)\n"
        "import re\n"
        "_DONE = re.compile(r'done' r'\\s+today', re.IGNORECASE | re.MULTILINE)\n"
        + files["tests/unit/test_service.py"]
    )

    found = {item.rule for item in checked(files) if item.path == "tests/unit/test_service.py"}
    assert "module-side-effect" not in found

    files["tests/unit/test_service.py"] += "\n_SERVICE = make_service()\n"
    [finding] = [i for i in checked(files) if i.rule == "module-side-effect"]
    assert "_SERVICE" in finding.message and "fixture" in finding.message


def _typed(files: dict[str, str]):
    from ..codegen.conftest import clean_files

    plan, code = source_plan()
    return [
        item
        for item in check_test_files(plan, files, approved_trace(), code, sources=clean_files())
        if item.rule == "test-type-error"
    ]


def test_reading_a_missing_product_attribute_is_an_error() -> None:
    files = clean_test_files()
    files["tests/integration/test_service.py"] = files["tests/integration/test_service.py"].replace(
        'assert task.title == "Buy milk"', "assert task.done is True"
    )

    found = _typed(files)

    assert [item.path for item in found] == ["tests/integration/test_service.py"]
    assert "done" in found[0].message


def test_a_test_calling_a_product_constructor_with_missing_arguments_is_an_error() -> None:
    """Found in the habit-tracker walkthrough: the regenerated suite built `HabitRepository()`
    without its required path in a shared helper; ten tests failed in setup, one run at a time.
    mypy over the tests and the product source reports it before anything runs."""
    files = clean_test_files()
    files["tests/unit/test_service.py"] = files["tests/unit/test_service.py"].replace(
        "TaskService(repository)", "TaskService()"
    )

    found = _typed(files)

    assert len(found) == 1
    assert found[0].severity == "error"
    assert found[0].path == "tests/unit/test_service.py"
    assert "repository" in found[0].message and "line 8" in found[0].message


def test_clean_tests_untyped_fixtures_and_fakes_pass_the_type_check() -> None:
    files = clean_test_files()
    files["tests/unit/test_fake.py"] = """\
from todo.service import TaskService


class FakeRepository:
    def save(self, task):
        pass


# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_with_fake(service, clock):
    fake = TaskService(FakeRepository())
    assert fake is not None
"""

    assert _typed(files) == []


def test_without_product_source_no_type_check_runs() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] = files["tests/unit/test_service.py"].replace(
        "TaskService(repository)", "TaskService()"
    )

    assert not any(item.rule == "test-type-error" for item in checked(files))


def test_test_style_and_trace_rules_only_warn() -> None:
    """Measured over three walkthroughs: shared-state and module-side-effect stopped P5 three
    times ('resolve it before the suite can run') and never pointed at a wrong test; the run
    and the type check judge the tests, style findings stay visible as warnings."""
    files = clean_test_files()
    files["tests/unit/test_service.py"] = (
        "import re\n_PATTERN = re.compile(compute())\nSTATE = []\n"
        + files["tests/unit/test_service.py"]
    )

    found = [item for item in checked(files) if item.rule in ADVISORY_TEST_RULES]

    assert {item.rule for item in found} >= {"module-side-effect", "shared-state"}
    assert {item.severity for item in found} == {"warning"}


def test_unsafe_tests_still_block() -> None:
    files = clean_test_files()
    files["tests/unit/test_service.py"] += "\n\ndef test_x():\n    eval('1')\n"

    unsafe = [item for item in checked(files) if item.rule == "unsafe-test-call"]

    assert unsafe and {item.severity for item in unsafe} == {"error"}
