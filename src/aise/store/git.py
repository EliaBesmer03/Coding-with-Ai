"""The only place that runs git: argument lists, no shell, hooks off, host config ignored."""

import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from aise.store.errors import GitError, StoreError
from aise.store.models import Author, Commit

AUTHOR_KIND_TRAILER = "Aise-Author-Kind"
_FIELD, _BODY_END, _RECORD = "\x1f", "\x1d", "\x1e"
_LOG_FORMAT = f"{_RECORD}%H{_FIELD}%an{_FIELD}%ae{_FIELD}%aI{_FIELD}%B{_BODY_END}"
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_ISOLATED_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}


def run_git(root: Path, *args: str, stdin: str | None = None, author: Author | None = None) -> str:
    command = ["-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false"]
    if author is not None:
        command += ["-c", f"user.name={author.name}", "-c", f"user.email={author.git_email}"]
    command += list(args)
    result = subprocess.run(
        ["git", "-C", str(root), *command],
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **_ISOLATED_ENV},
        check=False,
    )
    if result.returncode != 0:
        raise GitError(list(args), result.stderr or result.stdout)
    return result.stdout


def commit(root: Path, author: Author, reason: str) -> None:
    message = f"{reason.strip()}\n\n{AUTHOR_KIND_TRAILER}: {author.kind}\n"
    run_git(root, "commit", "--quiet", "-F", "-", stdin=message, author=author)


def log(root: Path, path: str | None = None, limit: int = 50) -> list[Commit]:
    args = ["log", f"--max-count={limit}", f"--format={_LOG_FORMAT}", "--name-only", "--no-renames"]
    if path is not None:
        args += ["--", path]
    raw = run_git(root, *args)
    return [_parse_record(record) for record in raw.split(_RECORD) if record.strip()]


def _parse_record(record: str) -> Commit:
    header, files = record.split(_BODY_END, 1)
    sha, name, email, date, body = header.split(_FIELD, 4)
    lines = body.strip().splitlines()
    kind = "agent"
    reason_lines = []
    for line in lines:
        if line.startswith(f"{AUTHOR_KIND_TRAILER}:"):
            kind = line.split(":", 1)[1].strip()
        else:
            reason_lines.append(line)
    author = Author(
        kind="developer" if kind == "developer" else "agent",
        name=name,
        email=email if kind == "developer" else None,
    )
    return Commit(
        sha=sha,
        author=author,
        reason="\n".join(reason_lines).strip(),
        at=datetime.fromisoformat(date),
        files=[f for f in files.strip().splitlines() if f],
    )


def committed_files(root: Path) -> set[str]:
    return set(run_git(root, "ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0")) - {""}


def changed_paths(root: Path) -> list[str]:
    """Working-tree changes vs HEAD (modified, deleted, untracked; gitignored excluded)."""
    raw = run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries = raw.split("\0")
    paths: set[str] = set()
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if not entry:
            continue
        status, path = entry[:2], entry[3:]
        paths.add(path)
        if status[0] in "RC":  # renames/copies carry the original path as the next entry
            paths.add(entries[index])
            index += 1
    return sorted(paths)


def is_commit_hash(sha: str) -> bool:
    return bool(_SHA.match(sha))


def _check_sha(sha: str) -> None:
    if not is_commit_hash(sha):
        raise StoreError(f"{sha!r} is not a commit hash")


def is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """True when `ancestor` is `descendant` or reachable from it in history."""
    _check_sha(ancestor)
    _check_sha(descendant)
    full = run_git(root, "rev-parse", "--verify", f"{ancestor}^{{commit}}").strip()
    try:
        base = run_git(root, "merge-base", full, f"{descendant}^{{commit}}").strip()
    except GitError:  # unrelated histories have no merge base
        return False
    return base == full


def show_patch(root: Path, sha: str) -> str:
    _check_sha(sha)
    return run_git(root, "show", "--format=", "--patch", "--no-color", f"{sha}^{{commit}}")


def global_identity() -> tuple[str | None, str | None]:
    """The developer's own git identity; the one git call that reads the host config."""

    def get(key: str) -> str | None:
        result = subprocess.run(
            ["git", "config", "--global", "--get", key],
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            check=False,
        )
        return result.stdout.strip() or None

    return get("user.name"), get("user.email")


def show_file(root: Path, sha: str, path: str) -> str | None:
    """Content of `path` at commit `sha`, or None if it did not exist there."""
    _check_sha(sha)
    if path not in run_git(root, "ls-tree", "-r", "--name-only", "-z", sha).split("\0"):
        return None
    return run_git(root, "show", f"{sha}:{path}")
