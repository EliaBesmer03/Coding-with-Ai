"""Static type check of generated Python source with mypy (nothing is imported or executed).

Found in the habit-tracker walkthrough: three real defects (a read-only property assigned,
swapped constructor arguments, a missing attribute used at start-up) passed every structural
check of P4 and surfaced only in P5, one 20-minute run at a time; a later revision brought one
back. mypy reports all of them in under a second. Third-party packages are not installed here,
so they are treated as untyped (no false errors from missing stubs).
"""

import hashlib
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_LINE = re.compile(
    r"^(?P<path>[^:]+):(?P<line>\d+): error: (?P<message>.*?)(?:\s+\[(?P<code>[a-z-]+)\])?$"
)
_CACHE: dict[str, list["TypeIssue"]] = {}
_CACHE_SIZE = 64


@dataclass(frozen=True)
class TypeIssue:
    path: str  # workspace-relative, e.g. src/todo/service.py
    line: int
    code: str  # mypy error code, e.g. attr-defined
    message: str


def type_issues(files: Mapping[str, str], *, tests: bool = False) -> list[TypeIssue]:
    """mypy errors for the Python files below `src/` (cached by content).

    With `tests`, files below `tests/` are checked against that source too; their test functions
    are usually unannotated, so their bodies are checked as well (`check_untyped_defs`).
    """
    roots = ("src/", "tests/") if tests else ("src/",)
    sources = {
        path: text
        for path, text in sorted(files.items())
        if path.startswith(roots) and path.endswith(".py")
    }
    if not any(path.startswith("src/") for path in sources):
        return []
    key = hashlib.sha256(repr(sorted(sources.items())).encode()).hexdigest()
    if key in _CACHE:
        return list(_CACHE[key])
    issues = _run(sources)
    if len(_CACHE) >= _CACHE_SIZE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = issues
    return list(issues)


def _run(sources: Mapping[str, str]) -> list[TypeIssue]:
    from mypy import api  # imported lazily: only code generation needs it

    with tempfile.TemporaryDirectory(prefix="aise-mypy-") as directory:
        root = Path(directory)
        for path, text in sources.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        config = root / "mypy.ini"
        config.write_text(
            "[mypy]\n"
            f"mypy_path = {root / 'src'}:{root}\n"
            "ignore_missing_imports = True\n"
            "explicit_package_bases = True\n"
            "follow_imports = silent\n"
            f"cache_dir = {root / '.mypy_cache'}\n"
            "[mypy-tests.*]\n"
            "check_untyped_defs = True\n",
            encoding="utf-8",
        )
        parts = [Path(path).parts for path in sources]
        packages = sorted({str(root / "src" / p[1]) for p in parts if p[0] == "src" and len(p) > 2})
        modules = sorted(
            str(root.joinpath(*p))
            for p in parts
            if (p[0] == "src" and len(p) == 2) or p[0] == "tests"
        )
        output, _, _ = api.run(
            [
                "--config-file", str(config), "--python-version", "3.12",
                "--no-error-summary", "--show-error-codes", "--hide-error-context",
                "--no-color-output", "--no-pretty", *packages, *modules,
            ]
        )  # fmt: skip
        prefix = f"{root}/"
        issues = []
        for line in output.splitlines():
            match = _LINE.match(line.strip())
            if match is None:
                continue
            path = match["path"].removeprefix(prefix)
            issues.append(
                TypeIssue(path, int(match["line"]), match["code"] or "misc", match["message"])
            )
        return issues
