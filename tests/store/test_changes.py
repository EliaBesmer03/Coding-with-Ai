from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace, developer_author
from aise.store.errors import StoreError

AGENT = Author(kind="agent", name="code-agent")
DEVELOPER = Author(kind="developer", name="Ada Lovelace", email="ada@example.org")


def workspace_with_code(tmp_path: Path) -> Workspace:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo app")
    ws.save(
        [
            FileChange(path="src/todo/service.py", content="class TaskService:\n    pass\n"),
            FileChange(path="design/class.mmd", content="classDiagram\n  class TaskService\n"),
        ],
        AGENT,
        "Generate service",
    )
    return ws


def test_clean_workspace_has_no_uncommitted_changes(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)

    assert ws.uncommitted_changes() == []


def test_hand_edits_deletes_and_new_files_are_listed(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    (ws.root / "src/todo/service.py").write_text("class TaskService:\n    def add(self): ...\n")
    (ws.root / "design/class.mmd").unlink()
    (ws.root / "src/todo/helpers.py").write_text("def slug(x): return x\n")

    assert ws.uncommitted_changes() == [
        "design/class.mmd",
        "src/todo/helpers.py",
        "src/todo/service.py",
    ]


def test_gitignored_files_are_not_listed(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    (ws.root / "src/todo/__pycache__").mkdir()
    (ws.root / "src/todo/__pycache__/service.pyc").write_bytes(b"\x00\x01")

    assert ws.uncommitted_changes() == []


def test_adopt_commits_hand_edits_as_the_developer(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    (ws.root / "src/todo/service.py").write_text("class TaskService:\n    def add(self): ...\n")
    (ws.root / "design/class.mmd").unlink()

    adoption = ws.adopt_changes(DEVELOPER, "Hand edit: add() and drop old diagram")

    assert adoption.commit is not None
    assert adoption.commit.author == DEVELOPER
    assert sorted(adoption.commit.files) == ["design/class.mmd", "src/todo/service.py"]
    assert adoption.ignored == []
    assert ws.uncommitted_changes() == []


def test_adopt_reports_but_does_not_commit_files_outside_the_allowlist(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    (ws.root / "notes.txt").write_text("my todo list for the todo app\n")
    (ws.root / "src/todo/service.py").write_text("class TaskService:\n    x = 1\n")

    adoption = ws.adopt_changes(DEVELOPER, "Hand edit")

    assert adoption.commit is not None
    assert adoption.commit.files == ["src/todo/service.py"]
    assert adoption.ignored == ["notes.txt"]
    assert ws.uncommitted_changes() == ["notes.txt"]


def test_adopt_with_only_ignored_files_makes_no_commit(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    (ws.root / "notes.txt").write_text("scratch\n")
    commits_before = len(ws.history())

    adoption = ws.adopt_changes(DEVELOPER, "Hand edit")

    assert adoption.commit is None
    assert adoption.ignored == ["notes.txt"]
    assert len(ws.history()) == commits_before


def test_diff_of_a_commit_contains_the_changed_lines(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    commit = ws.save(
        [FileChange(path="src/todo/service.py", content="class TaskService:\n    limit = 10\n")],
        AGENT,
        "Add limit",
    )

    diff = ws.diff(commit.sha)

    assert "-    pass" in diff
    assert "+    limit = 10" in diff
    assert "src/todo/service.py" in diff


@pytest.mark.parametrize("sha", ["--output=/tmp/pwned", "HEAD", "main", "abc", "xyz123456"])
def test_diff_accepts_only_commit_hashes(tmp_path: Path, sha: str) -> None:
    ws = workspace_with_code(tmp_path)

    with pytest.raises(StoreError, match="commit hash"):
        ws.diff(sha)


def test_developer_author_comes_from_global_git_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n  name = Grace Hopper\n  email = grace@example.org\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)

    assert developer_author() == Author(
        kind="developer", name="Grace Hopper", email="grace@example.org"
    )


def test_developer_author_falls_back_without_git_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_home = tmp_path / "home"
    empty_home.mkdir()
    monkeypatch.setenv("HOME", str(empty_home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty_home))

    assert developer_author() == Author(
        kind="developer", name="developer", email="developer@aise.local"
    )


def test_a_commit_lists_both_paths_of_a_move(tmp_path: Path) -> None:
    ws = workspace_with_code(tmp_path)
    text = ws.read("src/todo/service.py")
    commit = ws.save(
        [
            FileChange(path="src/todo/service.py", content=None),
            FileChange(path="src/todo/services.py", content=text),
        ],
        AGENT,
        "Rename module",
    )
    assert sorted(commit.files) == ["src/todo/service.py", "src/todo/services.py"]
