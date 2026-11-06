from pathlib import Path

import pytest

from aise.phases.testing import check_test_files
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
    assert task.done is True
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

    assert any(item.rule == "unsourced-snapshot" for item in checked(files))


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
