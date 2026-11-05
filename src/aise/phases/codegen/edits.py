"""Pure, atomic application of hash-safe full-file edits."""

import hashlib
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from aise.phases.codegen.models import AddFile, DeleteFile, FileEdit, ReplaceFile
from aise.store.errors import UnsafePathError
from aise.store.paths import classify

Preview = tuple[str, str, str]


class EditConflictError(ValueError):
    """An edit set no longer applies exactly to the current in-memory files."""


@dataclass(frozen=True)
class AppliedCode:
    files: dict[str, str]
    changed_paths: list[str]
    previews: list[Preview]


def apply_edits(files: Mapping[str, str], edits: list[FileEdit]) -> AppliedCode:
    """Validate every edit first, then return a changed copy or raise without partial output."""
    _validate_paths(edits)
    _validate_unique_paths(edits)
    ordered = sorted(edits, key=lambda item: item.path)
    for edit in ordered:
        _validate_edit(files, edit)

    changed: dict[str, str] = dict(files)
    previews: list[Preview] = []
    for edit in ordered:
        before = files.get(edit.path)
        if isinstance(edit, AddFile):
            if before is None:
                changed[edit.path] = edit.content
                previews.append((edit.path, "", edit.content))
        elif isinstance(edit, ReplaceFile):
            assert before is not None
            if before != edit.content:
                changed[edit.path] = edit.content
                previews.append((edit.path, before, edit.content))
        else:
            assert isinstance(edit, DeleteFile)
            if before is not None:
                changed.pop(edit.path)
                previews.append((edit.path, before, ""))
    return AppliedCode(
        files=changed,
        changed_paths=[path for path, _, _ in previews],
        previews=previews,
    )


def _validate_paths(edits: list[FileEdit]) -> None:
    for edit in edits:
        try:
            classify(edit.path)
        except UnsafePathError as exc:
            raise EditConflictError(f"path {edit.path!r} is unsafe or unsupported: {exc}") from exc
        if not (edit.path.startswith("src/") or edit.path in {"README.md", "pyproject.toml"}):
            raise EditConflictError(f"path {edit.path!r} is outside codegen edit scope")


def _validate_unique_paths(edits: list[FileEdit]) -> None:
    counts = Counter(edit.path for edit in edits)
    duplicates = sorted(path for path, count in counts.items() if count > 1)
    if duplicates:
        raise EditConflictError(
            f"path {duplicates[0]!r} has multiple edit operations in one atomic set"
        )


def _validate_edit(files: Mapping[str, str], edit: FileEdit) -> None:
    current = files.get(edit.path)
    if isinstance(edit, AddFile):
        if current is not None and current != edit.content:
            raise EditConflictError(f"{edit.path} already exists with different content")
        return
    if isinstance(edit, DeleteFile) and current is None:
        return
    if current is None:
        raise EditConflictError(f"{edit.path} is missing")
    actual = hashlib.sha256(current.encode()).hexdigest()
    if actual != edit.expected_sha256:
        raise EditConflictError(
            f"{edit.path} has a hash conflict: expected {edit.expected_sha256}, found {actual}"
        )
