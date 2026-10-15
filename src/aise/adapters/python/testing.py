"""pytest results → TestCase / coverage. The files are written by generated code inside the
sandbox, so they are untrusted: size-capped, DOCTYPE/entities refused, paths normalised."""

import json
import re
from posixpath import normpath
from xml.etree import ElementTree

from aise.adapters.base import Outcome, TestCase
from aise.adapters.sandbox import AdapterError

MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_MESSAGE = 4096
MAX_DETAILS = 16_384
CONTAINER_ROOT = "/work/"
_NODEID = re.compile(r"^tests/(?:[\w.-]+/)*[\w.-]+\.py(?:::[^:\s][^:\n\r\x00]*)*$")


class ReportError(AdapterError):
    pass


def parse_junit(raw: bytes) -> list[TestCase]:
    _check_size(raw)
    if re.search(rb"<!(DOCTYPE|ENTITY)", raw, re.IGNORECASE):
        raise ReportError("JUnit report contains a DOCTYPE/ENTITY declaration; refusing to parse")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ReportError(f"JUnit report is not valid XML: {exc}") from exc
    return [_testcase(element) for element in root.iter("testcase")]


def parse_coverage(raw: bytes) -> dict[str, float]:
    _check_size(raw)
    try:
        files = json.loads(raw).get("files", {})
    except (ValueError, AttributeError) as exc:
        raise ReportError(f"coverage report is not valid JSON: {exc}") from exc
    coverage = {}
    for path, data in files.items():
        relative = workspace_path(path)
        summary = data.get("summary", {}) if isinstance(data, dict) else {}
        statements = int(summary.get("num_statements", 0))
        covered = int(summary.get("covered_lines", 0))
        if relative is not None:
            coverage[relative] = covered / statements if statements else 1.0
    return coverage


def validate_nodeids(nodeids: list[str]) -> list[str]:
    """Only `tests/...py[::name...]`: no options, no traversal, no absolute paths."""
    for nodeid in nodeids:
        if not _NODEID.match(nodeid) or ".." in nodeid.split("::")[0].split("/"):
            raise ReportError(f"invalid test id {nodeid!r}; expected tests/<file>.py[::<test>]")
    return nodeids


def workspace_path(path: str) -> str | None:
    """Workspace-relative POSIX path, or None if the path points outside the workspace."""
    path = path.removeprefix(CONTAINER_ROOT)
    if not path or path.startswith("/"):
        return None
    normalised = normpath(path)
    if normalised == ".." or normalised.startswith("../"):
        return None
    return normalised


def _testcase(element: ElementTree.Element) -> TestCase:
    name = element.get("name", "")
    classname = element.get("classname", "")
    file = workspace_path(element.get("file", "")) or ""
    line = element.get("line")
    outcome: Outcome = "passed"
    message: str | None = None
    details: str | None = None
    results: tuple[tuple[str, Outcome], ...] = (
        ("failure", "failed"),
        ("error", "error"),
        ("skipped", "skipped"),
    )
    for tag, result in results:
        child = element.find(tag)
        if child is not None:
            outcome = result
            message = (child.get("message") or "")[:MAX_MESSAGE] or None
            details = (child.text or "")[:MAX_DETAILS] or None
            break
    return TestCase(
        nodeid=_nodeid(file, classname, name),
        file=file,
        line=int(line) + 1 if line and line.isdigit() else None,  # pytest writes 0-based lines
        outcome=outcome,
        duration_s=_seconds(element.get("time")),
        message=message,
        details=details,
    )


def _nodeid(file: str, classname: str, name: str) -> str:
    if not file:
        return f"{classname}::{name}"
    module = file.removesuffix(".py").replace("/", ".")
    test_class = classname.removeprefix(f"{module}.") if classname.startswith(f"{module}.") else ""
    return "::".join(part for part in (file, test_class, name) if part)


def _seconds(value: str | None) -> float:
    try:
        seconds = float(value or 0)
    except ValueError:
        return 0.0
    return seconds if seconds >= 0 and seconds == seconds else 0.0  # rejects negatives and NaN


def _check_size(raw: bytes) -> None:
    if len(raw) > MAX_REPORT_BYTES:
        raise ReportError(f"report is larger than 5 MB ({len(raw)} bytes); refusing to parse")
