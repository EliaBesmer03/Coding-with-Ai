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

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from pydantic import ValidationError

from aise.adapters.base import (
    ExecutionStage,
    FileCoverage,
    Outcome,
    TestCase,
    TestExecutionError,
    TestReport,
)
from aise.adapters.sandbox import AdapterError, Limits, Mount, SandboxLike

MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_MESSAGE = 4096
MAX_DETAILS = 16_384
CONTAINER_ROOT = "/work/"
TEST_BASE_IMAGE = "python:3.12-slim"
# httpx: the test clients of Starlette/FastAPI need it (habit-tracker walkthrough)
# pytest-timeout: one hanging test fails alone instead of the whole run timing out
TEST_TOOLS = ["pytest>=8", "pytest-cov>=5", "pytest-timeout>=2.3", "httpx>=0.27"]
PER_TEST_TIMEOUT_S = 60
# Found in the group-chat e2e run: a test left a ThreadPoolExecutor worker blocked on a live
# stream; every test had finished, but the interpreter waited for that thread at exit until the
# sandbox limit. The reports are written inside pytest.main, so the launcher exits hard after it.
PYTEST_LAUNCHER = (
    "import os, sys, pytest; code = int(pytest.main()); "
    "sys.stdout.flush(); sys.stderr.flush(); os._exit(code)"
)
OUTPUT_TAIL = 8192


def pytest_command() -> list[str]:
    return [
        "python", "-c", PYTEST_LAUNCHER, "-q", "-p", "no:cacheprovider",
        # a module that fails to import is reported as an error, the other modules still run
        "--import-mode=importlib", "--continue-on-collection-errors",
        f"--timeout={PER_TEST_TIMEOUT_S}",
        "-o", "junit_family=xunit1", "--junitxml=/out/junit.xml",
        "--cov=/work/src", "--cov-report=json:/out/coverage.json",
    ]  # fmt: skip


PYTEST_ENV = {
    "PYTHONPATH": "/work/src",
    "PYTHONDONTWRITEBYTECODE": "1",  # the workspace is mounted read-only
    "COVERAGE_FILE": "/tmp/.coverage",
}
_NODEID = re.compile(r"^tests/(?:[\w.-]+/)*[\w.-]+\.py(?:::[^:\s][^:\n\r\x00]*)*$")
_SCRIPT_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
_SCRIPT_TARGET = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
    r":[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$"
)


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
    """Legacy line-rate projection retained for existing adapter consumers."""
    return {
        path: detail.line_rate if detail.statements_total else 1.0
        for path, detail in parse_coverage_details(raw).items()
    }


def parse_coverage_details(raw: bytes) -> dict[str, FileCoverage]:
    _check_size(raw)
    try:
        payload = json.loads(raw)
    except (ValueError, AttributeError) as exc:
        raise ReportError(f"coverage report is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("files", {}), dict):
        raise ReportError("coverage report must contain a files object")
    files = payload.get("files", {})
    coverage: dict[str, FileCoverage] = {}
    for path, data in files.items():
        relative = workspace_path(path)
        if relative is None:
            continue
        summary = data.get("summary", {}) if isinstance(data, dict) else {}
        if not isinstance(summary, dict):
            raise ReportError(f"coverage summary for {relative} must be an object")
        statements = _count(summary.get("num_statements", 0), "num_statements", relative)
        covered = _count(summary.get("covered_lines", 0), "covered_lines", relative)
        missing_lines = _missing_lines(data, relative)
        branch_keys = ("covered_branches", "num_branches")
        has_branches = any(key in summary for key in branch_keys)
        branches_covered = (
            _count(summary.get("covered_branches"), "covered_branches", relative)
            if has_branches
            else None
        )
        branches_total = (
            _count(summary.get("num_branches"), "num_branches", relative) if has_branches else None
        )
        try:
            coverage[relative] = FileCoverage(
                line_rate=_rate(covered, statements),
                branch_rate=(
                    _rate(branches_covered, branches_total)
                    if branches_covered is not None and branches_total is not None
                    else None
                ),
                statements_covered=covered,
                statements_total=statements,
                branches_covered=branches_covered,
                branches_total=branches_total,
                missing_lines=missing_lines,
                missing_branches=_missing_branches(data, relative),
            )
        except ValidationError as exc:
            raise ReportError(f"coverage counts for {relative} are inconsistent: {exc}") from exc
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


def project_scripts(pyproject: str) -> list[tuple[str, str]]:
    """Declared console scripts as (name, "module:callable"), validated like codegen does."""
    try:
        scripts = tomllib.loads(pyproject).get("project", {}).get("scripts", {})
    except tomllib.TOMLDecodeError as exc:
        raise ReportError(f"pyproject.toml is not valid TOML: {exc}") from exc
    if not isinstance(scripts, dict):
        raise ReportError("[project.scripts] must be a table")
    found: list[tuple[str, str]] = []
    for name, target in scripts.items():
        if (
            not isinstance(name, str)
            or not _SCRIPT_NAME.fullmatch(name)
            or not isinstance(target, str)
            or not _SCRIPT_TARGET.fullmatch(target)
        ):
            raise ReportError(f"refusing unsafe console script {name!r} = {target!r}")
        found.append((name, target))
    return sorted(found)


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


def dependency_imports(dependencies: list[str]) -> frozenset[str]:
    """Top-level import names a declared dependency may legitimately provide."""
    names: set[str] = set()
    for dependency in dependencies:
        try:
            distribution = canonicalize_name(Requirement(dependency).name)
        except InvalidRequirement as exc:
            raise ReportError(f"invalid dependency {dependency!r}: {exc}") from exc
        names.add(distribution.replace("-", "_"))
    return frozenset(names)


_SCRIPT_INSTALLER = """\
import json, os, sys
scripts = json.loads(sys.argv[1])
for name, target in scripts:
    source = (
        "#!/usr/bin/env python3\\n"
        "import os, sys\\n"
        "os.environ['PYTHONPATH'] = ':'.join(\\n"
        "    part for part in (os.environ.get('PYTHONPATH', ''), '/work/src') if part\\n"
        ")\\n"
        "from importlib import import_module\\n"
        "module, _, attribute = " + json.dumps(target) + ".partition(':')\\n"
        "entry = import_module(module)\\n"
        "for part in attribute.split('.'):\\n"
        "    entry = getattr(entry, part)\\n"
        "sys.exit(entry())\\n"
    )
    path = os.path.join('/usr/local/bin', name)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(source)
    os.chmod(path, 0o755)
"""
TEST_IMAGE_VERSION = "2"  # bump when runner_dockerfile or _SCRIPT_INSTALLER changes


def runner_dockerfile(dependencies: list[str], scripts: list[tuple[str, str]] | None = None) -> str:
    """Test image: base + pytest tools, project deps and console-script wrappers."""
    install = json.dumps(["pip", "install", "--no-cache-dir", *TEST_TOOLS, *dependencies])
    lines = [f"FROM {TEST_BASE_IMAGE}", f"RUN {install}"]
    if scripts:
        lines.append(f"RUN {json.dumps(['python', '-c', _SCRIPT_INSTALLER, json.dumps(scripts)])}")
    return "\n".join(lines) + "\n"


def runner_image_tag(
    project: str, dependencies: list[str], scripts: list[tuple[str, str]] | None = None
) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-") or "project"
    key = json.dumps(
        [
            TEST_BASE_IMAGE,
            TEST_IMAGE_VERSION,
            TEST_TOOLS,
            sorted(dependencies),
            sorted(scripts or []),
        ]
    )
    return f"aise-test/{slug}:{hashlib.sha256(key.encode()).hexdigest()[:12]}"


async def run_pytest(
    sandbox: SandboxLike,
    root: Path,
    select: list[str] | None,
    timeout_s: float,
    *,
    branch_coverage: bool = False,
) -> TestReport:
    """Run the project's tests in the sandbox: /work read-only, /out for the reports."""
    targets = validate_nodeids(select) if select else ["tests"]
    root = root.resolve()
    try:
        await sandbox.ensure_available()
    except Exception as exc:
        raise _execution_error("daemon") from exc
    pyproject = root / "pyproject.toml"
    pyproject_text = pyproject.read_text() if pyproject.is_file() else ""
    dependencies = project_dependencies(pyproject_text) if pyproject_text else []
    scripts = project_scripts(pyproject_text) if pyproject_text else []
    image = runner_image_tag(root.name, dependencies, scripts)
    try:
        image_exists = await sandbox.image_exists(image)
    except Exception as exc:
        raise _execution_error("daemon") from exc
    if not image_exists:
        try:
            with tempfile.TemporaryDirectory() as context:
                await sandbox.build(Path(context), runner_dockerfile(dependencies, scripts), image)
        except Exception as exc:
            raise _execution_error("image_build") from exc

    try:
        out = Path(tempfile.mkdtemp(prefix="aise-out-"))
        out.chmod(0o777)  # the container runs as uid 1000
    except Exception as exc:
        raise _execution_error("container_run") from exc
    try:
        command = pytest_command()
        if branch_coverage:
            command.append("--cov-branch")
        try:
            result = await sandbox.run(
                image=image,
                command=[*command, *targets],
                mounts=[Mount(root, "/work"), Mount(out, "/out", read_only=False)],
                limits=Limits(timeout_s=timeout_s),
                env=PYTEST_ENV,
                workdir="/work",
            )
        except Exception as exc:
            raise _execution_error("container_run") from exc
        try:
            junit, coverage = out / "junit.xml", out / "coverage.json"
            tests = parse_junit(junit.read_bytes()) if junit.is_file() else []
            details = parse_coverage_details(coverage.read_bytes()) if coverage.is_file() else {}
            covered = {
                path: detail.line_rate if detail.statements_total else 1.0
                for path, detail in details.items()
            }
        except Exception as exc:
            raise _execution_error("report_parse") from exc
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
        coverage_details=details,
    )


def _count(value: object, name: str, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ReportError(f"coverage {name} for {path} must be a non-negative integer")
    return value


def _missing_lines(data: object, path: str) -> list[int]:
    values = data.get("missing_lines", []) if isinstance(data, dict) else []
    if not isinstance(values, list) or any(
        isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in values
    ):
        raise ReportError(f"coverage missing_lines for {path} must contain positive integers")
    return values


def _missing_branches(data: object, path: str) -> list[str]:
    values = data.get("missing_branches", []) if isinstance(data, dict) else []
    if not isinstance(values, list):
        raise ReportError(f"coverage missing_branches for {path} must be a list")
    result = []
    for value in values:
        if (
            not isinstance(value, list)
            or len(value) != 2
            or any(isinstance(line, bool) or not isinstance(line, int) for line in value)
        ):
            raise ReportError(f"coverage missing_branches for {path} contains an invalid arc")
        result.append(f"{value[0]}->{value[1]}")
    return result


def _rate(covered: int, total: int) -> float:
    return covered / total if total else 0.0


def _execution_error(stage: ExecutionStage) -> TestExecutionError:
    messages = {
        "daemon": "Docker is unavailable. Start Docker Desktop and try again.",
        "image_build": "The isolated test image could not be built. Check project dependencies.",
        "container_run": "The isolated test container could not be started.",
        "report_parse": "The sandbox produced an invalid test report.",
    }
    return TestExecutionError(stage, messages[stage])
