"""Exact P5 fingerprints and a symlink-safe isolated test workspace."""

import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from pydantic import BaseModel

from aise.phases.codegen import CodePlan
from aise.phases.testing.models import InputFingerprints
from aise.phases.testing.render import TestingArtifactError
from aise.store import Workspace

_METADATA = {
    "tests/aise-plan.json",
    "tests/aise-report.json",
    "tests/aise-mutation-report.json",
    "tests/aise-defect-proof.json",
}
_SNAPSHOT_ROOTS = ("design", "src", "tests")
_SNAPSHOT_FILES = ("requirements.md", "pyproject.toml")
_MAX_CANDIDATE_FILE = 256 * 1024
_MAX_CANDIDATE_TOTAL = 4 * 1024 * 1024
_MAX_CANDIDATE_FILES = 64


def fingerprint(files: Mapping[str, bytes]) -> str:
    """Hash exact path-bound bytes using the P5 file-set algorithm."""
    digest = hashlib.sha256()
    validated = []
    for path, content in files.items():
        if not isinstance(content, bytes):
            raise TestingArtifactError(f"fingerprint content for {path!r} must be bytes")
        validated.append((_path(path), content))
    for path, content in sorted(validated, key=lambda item: item[0].encode("utf-8")):
        encoded = path.encode("utf-8")
        digest.update(encoded)
        digest.update(b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def canonical_sha256(model: BaseModel) -> str:
    raw = json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def input_fingerprints(workspace: Workspace, code_plan: CodePlan) -> InputFingerprints:
    root = workspace.root
    return InputFingerprints(
        requirements_sha256=fingerprint(
            {"requirements.md": _read_regular(root, "requirements.md")}
        ),
        design_sha256=fingerprint(_tree(root, "design", required="design/design.json")),
        code_plan_sha256=canonical_sha256(code_plan),
        source_sha256=fingerprint(source_snapshot(workspace)),
    )


def source_snapshot(
    workspace: Workspace,
    replacements: Mapping[str, bytes] | None = None,
) -> dict[str, bytes]:
    """Return the exact `pyproject.toml` + `src/**` bytes used by the source fingerprint."""
    root = workspace.root
    snapshot = {
        "pyproject.toml": _read_regular(root, "pyproject.toml"),
        **_tree(root, "src"),
    }
    if replacements is None:
        return snapshot
    for path, content in replacements.items():
        safe = _path(path)
        if not (safe.startswith("src/") or safe == "pyproject.toml"):
            raise TestingArtifactError(f"replacement {safe} is not approved source")
        if not isinstance(content, bytes):
            raise TestingArtifactError(f"replacement {safe} must contain bytes")
        snapshot[safe] = content
    return snapshot


def tests_fingerprint(workspace: Workspace) -> str:
    files = {
        path: data for path, data in _tree(workspace.root, "tests").items() if path not in _METADATA
    }
    return fingerprint(files)


@contextmanager
def staged_workspace(
    workspace: Workspace,
    candidates: Mapping[str, bytes],
    *,
    source: Mapping[str, bytes] | None = None,
) -> Iterator[Path]:
    """Yield an isolated approved snapshot plus bounded candidate test files.

    `source` optionally replaces the approved `pyproject.toml` and `src/**` bytes for a
    temporary mutation run; it never touches the workspace.
    """
    checked = _candidate_files(candidates)
    snapshot: dict[str, bytes] = {}
    for path in _SNAPSHOT_FILES:
        target = workspace.root / path
        if target.exists() or target.is_symlink():
            snapshot[path] = _read_regular(workspace.root, path)
    for root_name in _SNAPSHOT_ROOTS:
        snapshot.update(_tree(workspace.root, root_name))
    snapshot = {path: data for path, data in snapshot.items() if path not in _METADATA}
    snapshot = {path: data for path, data in snapshot.items() if not path.startswith("tests/")}
    if source is not None:
        checked_source: dict[str, bytes] = {}
        for path, content in source.items():
            safe = _path(path)
            if not (safe.startswith("src/") or safe == "pyproject.toml"):
                raise TestingArtifactError(f"mutation source path {safe} is not approved source")
            if not isinstance(content, bytes):
                raise TestingArtifactError(f"mutation source {safe} must contain bytes")
            checked_source[safe] = content
        snapshot = {
            path: data
            for path, data in snapshot.items()
            if not path.startswith("src/") and path != "pyproject.toml"
        }
        snapshot.update(checked_source)
    snapshot.update(checked)

    with tempfile.TemporaryDirectory(prefix="aise-testing-") as directory:
        root = Path(directory)
        for path, content in snapshot.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        yield root


def _candidate_files(candidates: Mapping[str, bytes]) -> dict[str, bytes]:
    if len(candidates) > _MAX_CANDIDATE_FILES:
        raise TestingArtifactError("candidate suite exceeds 64 files")
    checked: dict[str, bytes] = {}
    total = 0
    for path, content in candidates.items():
        safe = _path(path, root="tests")
        if not isinstance(content, bytes):
            raise TestingArtifactError(f"candidate file {safe} must contain bytes")
        if safe in _METADATA:
            raise TestingArtifactError(f"candidate path {safe} is reserved metadata")
        if len(content) > _MAX_CANDIDATE_FILE:
            raise TestingArtifactError(f"candidate file {safe} exceeds 256 KiB")
        total += len(content)
        checked[safe] = content
    if total > _MAX_CANDIDATE_TOTAL:
        raise TestingArtifactError("candidate suite exceeds 4 MiB")
    return checked


def _tree(root: Path, relative: str, required: str | None = None) -> dict[str, bytes]:
    base = root / relative
    if not base.exists():
        if required is not None:
            raise TestingArtifactError(f"required file {required} is missing")
        return {}
    files: dict[str, bytes] = {}
    for target in sorted(base.rglob("*")):
        path = target.relative_to(root).as_posix()
        if target.is_symlink():
            raise TestingArtifactError(f"refusing symbolic link {path}")
        if target.is_file():
            files[path] = _read_no_symlink(target, path)
    if required is not None and required not in files:
        raise TestingArtifactError(f"required file {required} is missing")
    return files


def _read_regular(root: Path, relative: str) -> bytes:
    target = root / relative
    if target.is_symlink():
        raise TestingArtifactError(f"refusing symbolic link {relative}")
    if not target.is_file():
        raise TestingArtifactError(f"required file {relative} is missing")
    return _read_no_symlink(target, relative)


def _read_no_symlink(target: Path, relative: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags)
    except OSError as exc:
        raise TestingArtifactError(f"refusing unsafe or unreadable file {relative}") from exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise TestingArtifactError(f"refusing non-regular file {relative}")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            return stream.read()
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _path(value: str, root: str | None = None) -> str:
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise TestingArtifactError("path must be a safe workspace-relative POSIX path")
    parts = PurePosixPath(value).parts
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise TestingArtifactError("path must be a safe workspace-relative POSIX path")
    if any(part.casefold() == ".git" for part in parts):
        raise TestingArtifactError("path must not point into git metadata")
    if root is not None and (not parts or parts[0] != root):
        raise TestingArtifactError(f"path must stay under {root}/")
    return PurePosixPath(value).as_posix()
