"""The only place that runs git: argument lists, no shell, hooks off, host config ignored."""

import os
import subprocess
from datetime import datetime
from pathlib import Path

from aise.store.errors import GitError
from aise.store.models import Author, Commit

AUTHOR_KIND_TRAILER = "Aise-Author-Kind"
_FIELD, _BODY_END, _RECORD = "\x1f", "\x1d", "\x1e"
_LOG_FORMAT = f"{_RECORD}%H{_FIELD}%an{_FIELD}%ae{_FIELD}%aI{_FIELD}%B{_BODY_END}"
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
    args = ["log", f"--max-count={limit}", f"--format={_LOG_FORMAT}", "--name-only"]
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
