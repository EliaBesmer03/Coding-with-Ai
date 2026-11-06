import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aise.adapters import FileCoverage, TestCase, TestReport
from aise.adapters.python.testing import (
    ReportError,
    parse_coverage,
    parse_coverage_details,
    parse_junit,
    validate_nodeids,
)

REPORTS = Path(__file__).parent / "fixtures" / "reports"


def junit(*testcases: str) -> bytes:
    body = "".join(testcases)
    return f'<?xml version="1.0"?><testsuites><testsuite>{body}</testsuite></testsuites>'.encode()


def test_recorded_run_with_injected_bug_parses_into_test_cases() -> None:
    cases = parse_junit((REPORTS / "junit-injected-bug.xml").read_bytes())

    assert [(c.nodeid, c.outcome, c.line) for c in cases] == [
        ("tests/test_service.py::test_add_task", "passed", 8),
        ("tests/test_service.py::test_empty_title_is_rejected", "passed", 16),
        ("tests/test_service.py::test_complete_task", "passed", 22),
        ("tests/test_service.py::test_normalise[Buy Milk-buy-milk]", "failed", 28),
        ("tests/test_service.py::test_normalise[a  b-a-b]", "failed", 28),
    ]
    failed = cases[3]
    assert failed.file == "tests/test_service.py"
    assert failed.message is not None
    assert failed.message.startswith("AssertionError: assert 'buy_milk' == 'buy-milk'")
    assert failed.details is not None
    assert "tests/test_service.py:30: AssertionError" in failed.details


def test_recorded_coverage_parses_into_ratios_per_file() -> None:
    coverage = parse_coverage((REPORTS / "coverage-injected-bug.json").read_bytes())

    assert coverage["src/todo/util.py"] == 1.0
    assert 0 < coverage["src/todo/service.py"] < 1
    assert coverage["src/todo/cli.py"] == 0.0
    assert all(path.startswith("src/") for path in coverage)


def test_coverage_details_preserve_line_and_branch_counts() -> None:
    raw = json.dumps(
        {
            "files": {
                "/work/src/app.py": {
                    "summary": {
                        "covered_lines": 3,
                        "num_statements": 4,
                        "covered_branches": 1,
                        "num_branches": 2,
                    },
                    "missing_lines": [7],
                    "missing_branches": [[3, 7]],
                }
            }
        }
    ).encode()

    details = parse_coverage_details(raw)

    assert details == {
        "src/app.py": FileCoverage(
            line_rate=0.75,
            branch_rate=0.5,
            statements_covered=3,
            statements_total=4,
            branches_covered=1,
            branches_total=2,
            missing_lines=[7],
            missing_branches=["3->7"],
        )
    }
    assert parse_coverage(raw) == {"src/app.py": 0.75}


def test_old_test_reports_still_validate_without_coverage_details() -> None:
    report = TestReport.model_validate(
        {
            "status": "passed",
            "tests": [],
            "coverage": {"src/app.py": 1.0},
            "duration_s": 0.1,
            "output_tail": "1 passed",
        }
    )

    assert report.coverage_details == {}


def test_coverage_counts_and_rates_must_be_consistent() -> None:
    with pytest.raises(ValidationError, match="line_rate"):
        FileCoverage(
            line_rate=0.75,
            statements_covered=1,
            statements_total=2,
        )
    with pytest.raises(ValidationError, match="branch"):
        FileCoverage(
            line_rate=0.5,
            statements_covered=1,
            statements_total=2,
            branches_covered=1,
        )


def test_errors_skips_and_test_classes() -> None:
    cases = parse_junit(
        junit(
            '<testcase classname="tests.test_a.TestCart" name="test_total" '
            'file="tests/test_a.py" line="3" time="0.5">'
            '<error message="fixture db failed">Traceback ...</error></testcase>',
            '<testcase classname="tests.test_a" name="test_later" file="tests/test_a.py" '
            'line="9" time="0"><skipped message="not yet" /></testcase>',
        )
    )

    assert [(c.nodeid, c.outcome, c.message, c.duration_s) for c in cases] == [
        ("tests/test_a.py::TestCart::test_total", "error", "fixture db failed", 0.5),
        ("tests/test_a.py::test_later", "skipped", "not yet", 0.0),
    ]


def test_container_paths_are_made_workspace_relative() -> None:
    cases = parse_junit(
        junit('<testcase classname="tests.t" name="test_x" file="/work/tests/t.py" line="0" />')
    )
    coverage = parse_coverage(
        json.dumps(
            {
                "files": {
                    "/work/src/app/m.py": {"summary": {"covered_lines": 1, "num_statements": 4}}
                }
            }
        ).encode()
    )

    assert cases[0].file == "tests/t.py"
    assert cases[0].nodeid == "tests/t.py::test_x"
    assert coverage == {"src/app/m.py": 0.25}


def test_paths_outside_the_workspace_are_dropped() -> None:
    coverage = parse_coverage(
        json.dumps(
            {
                "files": {
                    "/etc/passwd": {"summary": {"covered_lines": 1, "num_statements": 1}},
                    "../outside.py": {"summary": {"covered_lines": 1, "num_statements": 1}},
                    "src/ok.py": {"summary": {"covered_lines": 0, "num_statements": 0}},
                }
            }
        ).encode()
    )
    cases = parse_junit(
        junit('<testcase classname="x" name="test_y" file="/etc/passwd" line="1" />')
    )

    assert coverage == {"src/ok.py": 1.0}
    assert cases[0].file == ""
    assert cases[0].nodeid == "x::test_y"


def test_long_messages_and_details_are_truncated() -> None:
    message = "m" * 10_000
    details = "d" * 50_000
    [case] = parse_junit(
        junit(
            f'<testcase classname="tests.t" name="test_x" file="tests/t.py" line="0">'
            f'<failure message="{message}">{details}</failure></testcase>'
        )
    )

    assert case.message is not None and len(case.message) <= 4096
    assert case.details is not None and len(case.details) <= 16_384


def test_oversized_report_is_rejected() -> None:
    with pytest.raises(ReportError, match="5 MB"):
        parse_junit(b"<testsuites>" + b" " * (5 * 1024 * 1024) + b"</testsuites>")


def test_doctype_and_entities_are_rejected() -> None:
    billion_laughs = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
        b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
        b"<testsuites>&lol2;</testsuites>"
    )

    with pytest.raises(ReportError, match="DOCTYPE"):
        parse_junit(billion_laughs)


def test_malformed_report_is_a_report_error() -> None:
    with pytest.raises(ReportError):
        parse_junit(b"<testsuites><testcase")
    with pytest.raises(ReportError):
        parse_coverage(b"{not json")


@pytest.mark.parametrize(
    "nodeid",
    [
        "tests/test_x.py",
        "tests/test_x.py::test_y",
        "tests/test_x.py::test_y[param-1]",
        "tests/api/test_x.py::TestCart::test_total",
        "tests/test_service.py::test_normalise[Buy Milk-buy-milk]",
    ],
)
def test_valid_nodeids_are_accepted(nodeid: str) -> None:
    assert validate_nodeids([nodeid]) == [nodeid]


@pytest.mark.parametrize(
    "nodeid",
    [
        "--co",
        "-p evil",
        "../x.py",
        "tests/../../etc/passwd.py",
        "src/test_x.py",
        "tests/x.py; rm -rf /",
        "tests/x.py::",
        "tests/x.py\n--co",
        "/work/tests/x.py",
    ],
)
def test_invalid_nodeids_are_rejected(nodeid: str) -> None:
    with pytest.raises(ReportError, match="test id"):
        validate_nodeids([nodeid])


def test_testcase_is_exported() -> None:
    assert TestCase.model_fields["outcome"].annotation is not None


def test_garbage_attribute_values_do_not_crash_the_parser() -> None:
    [case] = parse_junit(
        junit(
            '<testcase classname="tests.t" name="test_x" file="tests/t.py" line="-3" time="abc" />'
        )
    )

    assert (case.line, case.duration_s) == (None, 0.0)
