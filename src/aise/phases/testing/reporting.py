"""Validation of untrusted P5 test reports and count-backed coverage."""

import math
import re
from collections import Counter
from dataclasses import dataclass

from aise.adapters import CodeModel, TestReport
from aise.adapters.python.testing import ReportError, validate_nodeids
from aise.phases.testing.models import (
    CompletedExecution,
    RunEvidence,
    TestFinding,
    TestPlan,
    TestScenario,
)


@dataclass(frozen=True)
class CoverageSummary:
    line_rate: float
    branch_rate: float | None


def aggregate_coverage(report: TestReport) -> CoverageSummary:
    """Recompute aggregate rates from counts; never average reported percentages."""
    details = list(report.coverage_details.values())
    statements_covered = sum(item.statements_covered for item in details)
    statements_total = sum(item.statements_total for item in details)
    line_rate = statements_covered / statements_total if statements_total else 0.0
    if not details or any(item.branches_total is None for item in details):
        branch_rate = None
    else:
        branches_covered = sum(item.branches_covered or 0 for item in details)
        branches_total = sum(item.branches_total or 0 for item in details)
        branch_rate = branches_covered / branches_total if branches_total else 0.0
    return CoverageSummary(line_rate=line_rate, branch_rate=branch_rate)


def check_test_run(
    plan: TestPlan,
    run: RunEvidence,
    code: CodeModel,
    *,
    expected_plan_sha256: str,
    expected_tests_sha256: str,
    expected_source_commit_sha: str,
) -> list[TestFinding]:
    """Validate untrusted execution evidence against independently computed current inputs."""
    found: list[TestFinding] = []
    expected_fingerprints = (
        ("stale-plan", run.plan_sha256, expected_plan_sha256),
        ("stale-source", run.source_sha256, plan.inputs.source_sha256),
        ("stale-tests", run.tests_sha256, expected_tests_sha256),
        ("stale-source-commit", run.source_commit_sha, expected_source_commit_sha),
    )
    for rule, actual, expected_value in expected_fingerprints:
        if actual != expected_value:
            found.append(_error(rule, "run evidence does not match the current approved input"))
    if not isinstance(run.execution, CompletedExecution):
        return _sorted_findings(found)

    report = run.execution.report
    found.extend(_report_boundary_findings(report))
    for nodeid in run.selected_nodeids:
        if not _safe_nodeid(nodeid):
            found.append(
                _error("invalid-nodeid", "selected run contains an unsafe requested node ID")
            )
    expected_nodeids = {
        _scenario_nodeid(scenario)
        for scenario in plan.scenarios
        if scenario.automated and scenario.test_name is not None
    }
    reported = [item.nodeid for item in report.tests]
    bases = {_nodeid_base(item) for item in reported if _safe_nodeid(item)}
    if report.status in ("passed", "failed"):
        if run.kind == "full":
            for missing in sorted(expected_nodeids - bases):
                found.append(
                    _error(
                        "missing-result",
                        "planned test is absent from the full report",
                        trace_ref=missing,
                    )
                )
            for unknown in sorted(bases - expected_nodeids):
                found.append(
                    _error(
                        "unplanned-result",
                        "report contains an unplanned test",
                        trace_ref=unknown,
                    )
                )
        # pytest reports in collection (file) order, while requests are sorted node IDs.
        elif sorted(reported) != sorted(run.selected_nodeids):
            found.append(
                _error(
                    "selected-result-mismatch",
                    "selected report does not exactly match requested node IDs",
                )
            )
    if report.status == "passed" and any(item.outcome != "passed" for item in report.tests):
        found.append(_error("report-status", "passing report contains a non-passing result"))
    if report.status == "failed" and not any(
        item.outcome in ("failed", "error") for item in report.tests
    ):
        found.append(_error("report-status", "failed report contains no failed or error result"))
    for item in report.tests:
        if item.outcome == "skipped":
            found.append(
                _error(
                    "skipped-functional-test",
                    "reported functional test was skipped",
                    path=item.file if _plain_path(item.file) else None,
                    trace_ref=item.nodeid,
                )
            )
    if report.status in ("passed", "failed"):
        found.extend(_coverage_findings(plan, report, code))
    return _sorted_findings(found)


def _report_boundary_findings(report: TestReport) -> list[TestFinding]:
    found: list[TestFinding] = []
    if len(report.tests) > 300:
        found.append(_error("report-size", "report contains more than 300 test results"))
    if len(report.output_tail) > 8192:
        found.append(_error("report-text-limit", "report output exceeds 8192 characters"))
    if not math.isfinite(report.duration_s) or report.duration_s < 0:
        found.append(_error("report-duration", "report duration must be finite and non-negative"))
    counts = Counter(item.nodeid for item in report.tests)
    for nodeid, count in counts.items():
        if count > 1:
            found.append(
                _error("duplicate-result", "report contains a duplicate node ID", trace_ref=nodeid)
            )
    for item in report.tests:
        if not _safe_nodeid(item.nodeid):
            found.append(_error("invalid-nodeid", "report contains an unsafe test node ID"))
        node_path = item.nodeid.split("::", 1)[0]
        if not _test_path(item.file) or item.file != node_path:
            found.append(
                _error(
                    "unsafe-report-path",
                    "reported test path is unsafe or inconsistent",
                    path=item.file if _plain_path(item.file) else None,
                )
            )
        if (item.message is not None and len(item.message) > 4096) or (
            item.details is not None and len(item.details) > 16_384
        ):
            found.append(
                _error(
                    "report-text-limit",
                    "test result text exceeds its safe limit",
                    path=item.file if _plain_path(item.file) else None,
                )
            )
        if item.line is not None and item.line < 1:
            found.append(
                _error(
                    "report-line",
                    "reported test line must be positive",
                    path=item.file if _plain_path(item.file) else None,
                )
            )
        if not math.isfinite(item.duration_s) or item.duration_s < 0:
            found.append(
                _error(
                    "report-duration",
                    "test duration must be finite and non-negative",
                    path=item.file if _plain_path(item.file) else None,
                )
            )
    return found


def _coverage_findings(plan: TestPlan, report: TestReport, code: CodeModel) -> list[TestFinding]:
    found: list[TestFinding] = []
    source_paths = {module.path for module in code.modules}
    details = report.coverage_details
    if not details:
        return [_error("missing-coverage-details", "current report lacks count-backed coverage")]
    for path in sorted(source_paths - set(details)):
        found.append(
            _error(
                "missing-coverage-details",
                "approved source file lacks count-backed coverage",
                path=path,
            )
        )
    for path, detail in sorted(details.items()):
        finding_path = path if _plain_path(path) else None
        if not _plain_path(path) or not path.startswith("src/") or path not in source_paths:
            found.append(
                _error(
                    "unsafe-coverage-path",
                    "coverage path is not an approved source file",
                    path=finding_path,
                )
            )
        legacy = report.coverage.get(path)
        expected_legacy = detail.line_rate if detail.statements_total else 1.0
        if (
            legacy is None
            or not math.isfinite(legacy)
            or not 0 <= legacy <= 1
            or abs(legacy - expected_legacy) > 1e-9
        ):
            found.append(
                _error(
                    "coverage-rate-mismatch",
                    "legacy line rate does not match count-backed coverage",
                    path=finding_path,
                )
            )
        if detail.branches_total is None:
            found.append(
                _error(
                    "missing-branch-coverage",
                    "current report lacks branch counts",
                    path=finding_path,
                )
            )
    for path in sorted(set(report.coverage) - set(details)):
        found.append(
            _error(
                "coverage-rate-mismatch",
                "legacy coverage has no count-backed detail",
                path=path if _plain_path(path) else None,
            )
        )
    summary = aggregate_coverage(report)
    if summary.line_rate < plan.line_coverage_target:
        found.append(
            _warning(
                "line-coverage-target",
                f"aggregate line coverage {summary.line_rate:.3f} is below target "
                f"{plan.line_coverage_target:.3f}",
            )
        )
    if summary.branch_rate is not None and summary.branch_rate < plan.branch_coverage_target:
        found.append(
            _warning(
                "branch-coverage-target",
                f"aggregate branch coverage {summary.branch_rate:.3f} is below target "
                f"{plan.branch_coverage_target:.3f}",
            )
        )
    return found


def _safe_nodeid(nodeid: str) -> bool:
    try:
        validate_nodeids([nodeid])
    except ReportError:
        return False
    return len(nodeid) <= 1024


def _scenario_nodeid(scenario: TestScenario) -> str:
    assert scenario.test_name is not None
    return f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"


def _nodeid_base(nodeid: str) -> str:
    parts = nodeid.split("::")
    if parts:
        parts[-1] = re.sub(r"\[[^\n\r\x00]*\]$", "", parts[-1])
    return "::".join(parts)


def _test_path(path: str) -> bool:
    return _plain_path(path) and path.startswith("tests/")


def _plain_path(path: str) -> bool:
    return (
        bool(path)
        and not path.startswith("/")
        and "\\" not in path
        and "\x00" not in path
        and all(
            part not in ("", ".", "..") and part.casefold() != ".git" for part in path.split("/")
        )
    )


def _error(
    rule: str,
    message: str,
    *,
    path: str | None = None,
    scenario_id: str | None = None,
    trace_ref: str | None = None,
) -> TestFinding:
    return TestFinding(
        rule=rule,
        severity="error",
        message=message,
        scenario_id=scenario_id,
        path=path,
        trace_ref=trace_ref,
    )


def _warning(rule: str, message: str) -> TestFinding:
    return TestFinding(rule=rule, severity="warning", message=message)


def _sorted_findings(found: list[TestFinding]) -> list[TestFinding]:
    return sorted(
        found,
        key=lambda item: (
            item.rule,
            item.path or "",
            item.scenario_id or "",
            item.trace_ref or "",
            item.message,
        ),
    )
