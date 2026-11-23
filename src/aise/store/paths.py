"""Path allowlist: every workspace path is checked here before any filesystem access.

Paths come from LLM agents, so they are untrusted. A path is accepted only if it is a plain
relative POSIX path, matches the allowlist, and still matches it after symlinks are resolved.
"""

import re
from pathlib import Path, PurePosixPath

from aise.store.errors import UnsafePathError
from aise.store.models import ArtifactKind

_TREES = {"src": ArtifactKind.CODE, "tests": ArtifactKind.TEST, "deploy": ArtifactKind.DEPLOYMENT}
DESIGN_MODEL = "design/design.json"  # structured design (P2); the .mmd views are generated
_FILES = {
    "requirements.md": ArtifactKind.REQUIREMENTS,
    "README.md": ArtifactKind.DOC,
    "pyproject.toml": ArtifactKind.CODE,  # P4 owns dependencies and runtime metadata
}


def classify(path: str) -> ArtifactKind:
    """Artefact kind of an allowed path; raises UnsafePathError for anything else."""
    parts = path.split("/")
    if not path or "\\" in path or path.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise UnsafePathError(f"'{path}' is not a plain relative workspace path")
    if any(p.casefold() == ".git" for p in parts):
        raise UnsafePathError(f"'{path}' points into a git directory")

    if is_local_secret(path):
        raise UnsafePathError(
            f"'{path}' holds developer-local deployment secrets and is never stored by aise"
        )
    if len(parts) == 1 and parts[0] in _FILES:
        return _FILES[parts[0]]
    if (
        len(parts) == 2
        and parts[0] == "design"
        and (parts[1].endswith(".mmd") or parts[1] == DESIGN_MODEL.removeprefix("design/"))
    ):
        return ArtifactKind.DIAGRAM
    if len(parts) >= 2 and parts[0] in _TREES:
        return _TREES[parts[0]]
    raise UnsafePathError(
        f"'{path}' is outside the allowed artefact paths "
        "(requirements.md, README.md, pyproject.toml, design/*.mmd, design/design.json, "
        "src/, tests/, deploy/)"
    )


LOCAL_SECRET_FILES = ("deploy/.env", "deploy/config.env")
LOCAL_SECRET_DIR = "deploy/secrets"


def is_local_secret(path: str) -> bool:
    """Developer-local deployment values (real secrets): never written, read or committed."""
    folded = path.casefold()
    return folded in LOCAL_SECRET_FILES or folded.startswith(LOCAL_SECRET_DIR + "/")


def resolve(root: Path, path: str) -> Path:
    """Absolute location of `path`; rejects it if symlinks lead outside the allowlist."""
    kind = classify(path)
    target = root / PurePosixPath(path)
    resolved = target.resolve()
    if not resolved.is_relative_to(root):
        raise UnsafePathError(f"'{path}' resolves outside the workspace")
    real = resolved.relative_to(root).as_posix()
    if classify(real) is not kind:
        raise UnsafePathError(f"'{path}' resolves to '{real}'")
    return target


_SYSTEM_PATHS = re.compile(
    r"^\.aise/(workflow\.json|conversations/[a-z0-9-]+\.jsonl|proposals/[a-z0-9-]+\.json"
    r"|changes/CHG-[1-9][0-9]*\.json)$"
)


def resolve_system(root: Path, path: str) -> Path:
    """Workflow state files (not reachable through the agent-facing allowlist)."""
    if not _SYSTEM_PATHS.match(path):
        raise UnsafePathError(f"'{path}' is not a workflow system file")
    target = root / PurePosixPath(path)
    resolved = target.resolve()
    if not resolved.is_relative_to(root) or resolved.relative_to(root).as_posix() != path:
        raise UnsafePathError(f"'{path}' resolves outside its place in the workspace")
    return target
