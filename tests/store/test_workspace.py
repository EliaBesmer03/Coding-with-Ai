import subprocess
from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.store.errors import NothingToCommitError, StoreError, WorkspaceNotFoundError

DESIGNER = Author(kind="agent", name="design-agent")
DEVELOPER = Author(kind="developer", name="Ada Lovelace", email="ada@example.org")


def new_workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "todo", name="Todo App", description="A small todo list")


def test_create_lays_out_the_workspace(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    for expected in [".aise/project.toml", ".gitignore", "design", "src", "tests", "deploy"]:
        assert (ws.root / expected).exists(), expected
    assert ws.info.name == "Todo App"
    assert ws.info.slug == "todo-app"
    assert ws.info.description == "A small todo list"


def test_create_makes_one_initial_commit(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    [initial] = ws.history()
    assert initial.author == Author(kind="agent", name="aise")
    assert ".aise/project.toml" in initial.files


def test_create_refuses_a_non_empty_directory(tmp_path: Path) -> None:
    target = tmp_path / "busy"
    target.mkdir()
    (target / "something.txt").write_text("keep me")

    with pytest.raises(StoreError):
        Workspace.create(target, name="x", description="y")

    assert not (target / ".git").exists()


def test_open_reads_an_existing_workspace(tmp_path: Path) -> None:
    created = new_workspace(tmp_path)

    opened = Workspace.open(created.root)

    assert opened.info == created.info


def test_open_on_a_plain_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        Workspace.open(tmp_path)


def test_save_of_several_files_is_exactly_one_commit(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    commit = ws.save(
        [
            FileChange(path="design/class.mmd", content="classDiagram\n  class Task\n"),
            FileChange(path="src/todo/task.py", content="class Task:\n    pass\n"),
            FileChange(path="tests/test_task.py", content="def test_task():\n    pass\n"),
        ],
        DESIGNER,
        "Add Task class to design, code and tests",
    )

    history = ws.history()
    assert len(history) == 2
    assert history[0] == commit
    assert commit.author == DESIGNER
    assert commit.reason == "Add Task class to design, code and tests"
    assert sorted(commit.files) == ["design/class.mmd", "src/todo/task.py", "tests/test_task.py"]
    assert ws.read("src/todo/task.py") == "class Task:\n    pass\n"


def test_multi_line_reason_and_developer_email_round_trip(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    reason = "Rename Task to TodoItem\n\nRequested in review: the domain calls them items."

    commit = ws.save([FileChange(path="src/item.py", content="x = 1\n")], DEVELOPER, reason)

    assert commit.reason == reason
    assert commit.author == DEVELOPER


def test_delete_is_a_change_with_no_content(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    ws.save([FileChange(path="src/old.py", content="x = 1\n")], DESIGNER, "add")

    commit = ws.save([FileChange(path="src/old.py", content=None)], DESIGNER, "remove old module")

    assert commit.files == ["src/old.py"]
    assert not (ws.root / "src/old.py").exists()


def test_history_can_be_filtered_by_path(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    ws.save([FileChange(path="src/a.py", content="a = 1\n")], DESIGNER, "add a")
    ws.save([FileChange(path="src/b.py", content="b = 1\n")], DESIGNER, "add b")
    ws.save([FileChange(path="src/a.py", content="a = 2\n")], DESIGNER, "change a")

    assert [c.reason for c in ws.history("src/a.py")] == ["change a", "add a"]
    assert [c.reason for c in ws.history(limit=2)] == ["change a", "add b"]


def test_saving_identical_content_is_reported_not_committed(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    ws.save([FileChange(path="src/a.py", content="a = 1\n")], DESIGNER, "add a")

    with pytest.raises(NothingToCommitError):
        ws.save([FileChange(path="src/a.py", content="a = 1\n")], DESIGNER, "no-op")

    assert len(ws.history()) == 2


def test_host_git_config_does_not_leak_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        "[user]\n  name = Someone Else\n  email = else@example.org\n"
        "[init]\n  defaultBranch = master\n"
        "[commit]\n  gpgsign = true\n"
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)

    ws = new_workspace(tmp_path)
    commit = ws.save([FileChange(path="src/a.py", content="a = 1\n")], DESIGNER, "add a")

    branch = subprocess.run(
        ["git", "-C", str(ws.root), "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert branch == "main"
    assert commit.author == DESIGNER
