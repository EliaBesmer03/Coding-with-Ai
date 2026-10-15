from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.store.errors import StoreError, UnsafePathError

AGENT = Author(kind="agent", name="code-agent")


def test_read_at_returns_the_content_of_an_older_commit(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")
    first = ws.save([FileChange(path="src/a.py", content="a = 1\n")], AGENT, "v1")
    second = ws.save([FileChange(path="src/a.py", content="a = 2\n")], AGENT, "v2")

    assert ws.read_at(first.sha, "src/a.py") == "a = 1\n"
    assert ws.read_at(second.sha, "src/a.py") == "a = 2\n"


def test_read_at_is_none_before_the_file_existed(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")
    before = ws.history(limit=1)[0]
    ws.save([FileChange(path="src/new.py", content="x = 1\n")], AGENT, "add")

    assert ws.read_at(before.sha, "src/new.py") is None


@pytest.mark.parametrize("sha", ["HEAD", "--output=/tmp/x", "main", "abc"])
def test_read_at_accepts_only_commit_hashes(tmp_path: Path, sha: str) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")

    with pytest.raises(StoreError, match="commit hash"):
        ws.read_at(sha, "src/a.py")


@pytest.mark.parametrize("path", [".git/config", "../outside.txt", ".aise/project.toml"])
def test_read_at_respects_the_path_allowlist(tmp_path: Path, path: str) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo")
    sha = ws.history(limit=1)[0].sha

    with pytest.raises(UnsafePathError):
        ws.read_at(sha, path)
