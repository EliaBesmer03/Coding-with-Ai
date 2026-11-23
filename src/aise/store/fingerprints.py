"""Exact, path-bound fingerprints of workspace files and typed models (shared by P5 and P6).

`file_set_sha256` hashes exact bytes (no line-ending normalisation) bound to their sorted
POSIX paths; `canonical_json_sha256` hashes a Pydantic model's canonical JSON. `read_tree` and
`read_regular` read workspace files without following symbolic links.
"""

import hashlib
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from pydantic import BaseModel

from aise.store.errors import StoreError


class FingerprintError(StoreError):
    """A file cannot be fingerprinted safely (symlink, non-regular file, bad path)."""


def file_set_sha256(files: Mapping[str, bytes]) -> str:
    """Hash exact path-bound bytes: sorted by UTF-8 path, each as path NUL length content."""
    digest = hashlib.sha256()
    validated = []
    for path, content in files.items():
        if not isinstance(content, bytes):
            raise FingerprintError(f"fingerprint content for {path!r} must be bytes")
        validated.append((safe_relative_path(path), content))
    for path, content in sorted(validated, key=lambda item: item[0].encode("utf-8")):
        encoded = path.encode("utf-8")
        digest.update(encoded)
        digest.update(b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def canonical_json_sha256(model: BaseModel) -> str:
    raw = json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def read_tree(root: Path, relative: str) -> dict[str, bytes]:
    """Every regular file under `relative` (empty if it does not exist); symlinks refused."""
    base = root / relative
    if base.is_symlink():
        raise FingerprintError(f"refusing symbolic link {relative}")
    if not base.exists():
        return {}
    files: dict[str, bytes] = {}
    for target in sorted(base.rglob("*")):
        path = target.relative_to(root).as_posix()
        if target.is_symlink():
            raise FingerprintError(f"refusing symbolic link {path}")
        if target.is_file():
            files[path] = _read_no_symlink(target, path)
    return files


def read_regular(root: Path, relative: str) -> bytes:
    target = root / relative
    if target.is_symlink():
        raise FingerprintError(f"refusing symbolic link {relative}")
    if not target.is_file():
        raise FingerprintError(f"required file {relative} is missing")
    return _read_no_symlink(target, relative)


def safe_relative_path(value: str) -> str:
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise FingerprintError("path must be a safe workspace-relative POSIX path")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise FingerprintError("path must be a safe workspace-relative POSIX path")
    if any(part.casefold() == ".git" for part in PurePosixPath(value).parts):
        raise FingerprintError("path must not point into git metadata")
    return PurePosixPath(value).as_posix()


def _read_no_symlink(target: Path, relative: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags)
    except OSError as exc:
        raise FingerprintError(f"refusing unsafe or unreadable file {relative}") from exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FingerprintError(f"refusing non-regular file {relative}")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            return stream.read()
    finally:
        if descriptor >= 0:
            os.close(descriptor)
