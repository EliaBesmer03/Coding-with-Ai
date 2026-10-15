"""pytest results → TestCase / coverage. The files are written by generated code inside the
sandbox, so they are untrusted: size-capped, DOCTYPE/entities refused, paths normalised."""

import hashlib
import json
import re
import shutil
import tempfile
import tomllib
from pathlib import Path
from posixpath import normpath
from typing import Literal
from xml.etree import ElementTree

from aise.adapters.base import Outcome, TestCase, TestReport
from aise.adapters.sandbox import AdapterError, Limits, Mount, SandboxLike

MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_MESSAGE = 4096
MAX_DETAILS = 16_384
CONTAINER_ROOT = "/work/"
TEST_BASE_IMAGE = "python:3.12-slim"
TEST_TOOLS = ["pytest>=8", "pytest-cov>=5"]
OUTPUT_TAIL = 8192
PYTEST_COMMAND = [
    "python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
    "-o", "junit_family=xunit1", "--junitxml=/out/junit.xml",
    "--cov=/work/src", "--cov-report=json:/out/coverage.json",
]  # fmt: skip
PYTEST_ENV = {
    "PYTHONPATH": "/work/src",
    "PYTHONDONTWRITEBYTECODE": "1",  # the workspace is mounted read-only
    "COVERAGE_FILE": "/tmp/.coverage",
}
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


def project_dependencies(pyproject: str) -> list[str]:
    """`[project] dependencies` of the developed project; refuses option/command-like ones."""
    try:
        dependencies = tomllib.loads(pyproject).get("project", {}).get("dependencies", [])
    except tomllib.TOMLDecodeError as exc:
        raise ReportError(f"pyproject.toml is not valid TOML: {exc}") from exc
    return check_dependencies(dependencies)


def check_dependencies(dependencies: list[str]) -> list[str]:
    """PEP 508 strings only: nothing pip would read as an option, nothing spanning lines."""
    for dependency in dependencies:
        if (
            not isinstance(dependency, str)
            or dependency.strip().startswith("-")
            or any(ch in dependency for ch in "\n\r\x00")
        ):
            raise ReportError(f"refusing dependency {dependency!r} (looks like an option/command)")
    return list(dependencies)


def runner_dockerfile(dependencies: list[str]) -> str:
    """Test image: base + pytest tools + project deps, installed via exec form (no shell)."""
    install = json.dumps(["pip", "install", "--no-cache-dir", *TEST_TOOLS, *dependencies])
    return f"FROM {TEST_BASE_IMAGE}\nRUN {install}\n"


def runner_image_tag(project: str, dependencies: list[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-") or "project"
    key = json.dumps([TEST_BASE_IMAGE, TEST_TOOLS, sorted(dependencies)])
    return f"aise-test/{slug}:{hashlib.sha256(key.encode()).hexdigest()[:12]}"


async def run_pytest(
    sandbox: SandboxLike, root: Path, select: list[str] | None, timeout_s: float
) -> TestReport:
    """Run the project's tests in the sandbox: /work read-only, /out for the reports."""
    targets = validate_nodeids(select) if select else ["tests"]
    root = root.resolve()
    await sandbox.ensure_available()
    pyproject = root / "pyproject.toml"
    dependencies = project_dependencies(pyproject.read_text()) if pyproject.is_file() else []
    image = runner_image_tag(root.name, dependencies)
    if not await sandbox.image_exists(image):
        with tempfile.TemporaryDirectory() as context:
            await sandbox.build(Path(context), runner_dockerfile(dependencies), image)

    out = Path(tempfile.mkdtemp(prefix="aise-out-"))
    try:
        out.chmod(0o777)  # the container runs as uid 1000
        result = await sandbox.run(
            image=image,
            command=[*PYTEST_COMMAND, *targets],
            mounts=[Mount(root, "/work"), Mount(out, "/out", read_only=False)],
            limits=Limits(timeout_s=timeout_s),
            env=PYTEST_ENV,
            workdir="/work",
        )
        junit, coverage = out / "junit.xml", out / "coverage.json"
        tests = parse_junit(junit.read_bytes()) if junit.is_file() else []
        covered = parse_coverage(coverage.read_bytes()) if coverage.is_file() else {}
    finally:
        shutil.rmtree(out, ignore_errors=True)

    status: Literal["passed", "failed", "error", "timeout"] = "error"
    if result.timed_out:
        status = "timeout"
    elif result.exit_code == 0:
        status = "passed"
    elif result.exit_code == 1:
        status = "failed"
    return TestReport(
        status=status,
        tests=tests,
        coverage=covered,
        duration_s=result.duration_s,
        output_tail=result.output[-OUTPUT_TAIL:],
    )
