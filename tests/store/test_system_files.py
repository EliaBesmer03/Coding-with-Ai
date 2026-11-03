from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.store.errors import UnsafePathError

SYSTEM = Author(kind="agent", name="aise")


def new_workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "ws", name="Todo", description="todo app")


def test_state_and_conversation_are_committed_together(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    commit = ws.save_system(
        [
            FileChange(path=".aise/workflow.json", content='{"version": 1}\n'),
            FileChange(path=".aise/conversations/design.jsonl", content='{"role": "user"}\n'),
        ],
        SYSTEM,
        "design -> in review",
    )

    assert sorted(commit.files) == [".aise/conversations/design.jsonl", ".aise/workflow.json"]
    assert commit.author == SYSTEM
    assert (ws.root / ".aise/workflow.json").read_text() == '{"version": 1}\n'
    assert ws.uncommitted_changes() == []


@pytest.mark.parametrize(
    "path",
    [
        ".aise/project.toml",
        ".aise/trace.json",
        ".aise/conversations/../project.toml",
        ".aise/conversations/Design.jsonl",
        ".aise/conversations/design.json",
        ".aise/conversations/sub/design.jsonl",
        ".aise/proposals/Design.json",
        ".aise/proposals/sub/design.json",
        ".aise/proposals/../workflow.json",
        ".aise/proposals/design.jsonl",
        ".git/config",
        "src/x.py",
        "requirements.md",
    ],
)
def test_save_system_accepts_only_the_system_paths(tmp_path: Path, path: str) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(UnsafePathError):
        ws.save_system([FileChange(path=path, content="x\n")], SYSTEM, "evil")


def test_agent_save_still_cannot_write_system_files(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(UnsafePathError):
        ws.save([FileChange(path=".aise/workflow.json", content="{}\n")], SYSTEM, "evil")


def test_symlinked_conversation_directory_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (ws.root / ".aise" / "conversations").symlink_to(outside)

    with pytest.raises(UnsafePathError):
        ws.save_system(
            [FileChange(path=".aise/conversations/design.jsonl", content="x\n")], SYSTEM, "evil"
        )

    assert list(outside.iterdir()) == []


def test_proposals_are_system_files(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    path = ".aise/proposals/design.json"

    ws.save_system([FileChange(path=path, content="{}\n")], SYSTEM, "proposal")
    commit = ws.save_system([FileChange(path=path, content=None)], SYSTEM, "accepted")

    assert commit.files == [path]
    assert not (ws.root / path).exists()
