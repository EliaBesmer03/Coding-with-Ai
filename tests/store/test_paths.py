import subprocess
from pathlib import Path

import pytest

from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.store.errors import RejectedChangeError, UnsafePathError

AGENT = Author(kind="agent", name="code-agent")


def new_workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "ws", name="Todo", description="todo app")


def snapshot(ws: Workspace) -> dict[str, bytes]:
    """Every file in the workspace, including .git/, so 'nothing changed' is checkable."""
    return {str(p.relative_to(ws.root)): p.read_bytes() for p in ws.root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "path",
    [
        ".git/hooks/pre-commit",
        ".git/config",
        ".GIT/hooks/pre-commit",
        "src/.git/hooks/pre-commit",
        ".aise/project.toml",
        ".gitignore",
        "/etc/passwd",
        "src/../.git/config",
        "src/./x.py",
        "src//x.py",
        "design/x.txt",
        "design/sub/x.mmd",
        "design/other.json",
        "design/sub/design.json",
        "notes.txt",
        "x/pyproject.toml",
        ".aise/pyproject.toml",
        "",
        "src\\x.py",
    ],
)
def test_disallowed_paths_are_rejected_and_nothing_changes(tmp_path: Path, path: str) -> None:
    ws = new_workspace(tmp_path)
    before = snapshot(ws)

    with pytest.raises(UnsafePathError):
        ws.save([FileChange(path=path, content="#!/bin/sh\necho pwned\n")], AGENT, "evil")

    assert snapshot(ws) == before


def test_symlink_pointing_outside_the_workspace_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (ws.root / "src" / "escape").symlink_to(outside)

    with pytest.raises(UnsafePathError):
        ws.save([FileChange(path="src/escape/x.py", content="x = 1\n")], AGENT, "evil")

    assert list(outside.iterdir()) == []


def test_symlink_pointing_into_git_hooks_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    (ws.root / "src" / "hooks").symlink_to(ws.root / ".git" / "hooks")

    with pytest.raises(UnsafePathError):
        ws.save([FileChange(path="src/hooks/pre-commit", content="echo pwned\n")], AGENT, "evil")

    assert not (ws.root / ".git" / "hooks" / "pre-commit").exists()


def test_one_bad_change_rejects_the_whole_save(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    before = snapshot(ws)

    with pytest.raises(UnsafePathError):
        ws.save(
            [
                FileChange(path="src/ok.py", content="x = 1\n"),
                FileChange(path=".git/hooks/post-commit", content="echo pwned\n"),
            ],
            AGENT,
            "mixed",
        )

    assert snapshot(ws) == before


def test_deleting_an_untracked_file_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    (ws.root / "src" / "scratch.py").write_text("hand-made, never committed\n")

    with pytest.raises(RejectedChangeError, match="not tracked"):
        ws.save([FileChange(path="src/scratch.py", content=None)], AGENT, "cleanup")

    assert (ws.root / "src" / "scratch.py").exists()


def test_oversized_file_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(RejectedChangeError, match="1 MB"):
        ws.save([FileChange(path="src/big.py", content="x" * 1_048_577)], AGENT, "big")

    assert not (ws.root / "src" / "big.py").exists()


def test_too_many_files_in_one_save_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    changes = [FileChange(path=f"src/m{i}.py", content="x = 1\n") for i in range(201)]

    with pytest.raises(RejectedChangeError, match="200"):
        ws.save(changes, AGENT, "flood")

    assert not (ws.root / "src" / "m0.py").exists()


def test_duplicate_paths_in_one_save_are_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(RejectedChangeError, match="twice"):
        ws.save(
            [
                FileChange(path="src/a.py", content="a = 1\n"),
                FileChange(path="src/a.py", content="a = 2\n"),
            ],
            AGENT,
            "dup",
        )


def test_content_with_an_api_key_from_the_environment_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-test-0123456789abcdef"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    ws = new_workspace(tmp_path)

    with pytest.raises(RejectedChangeError, match="OPENAI_API_KEY"):
        ws.save(
            [FileChange(path="deploy/.env.example", content=f"KEY={secret}\n")], AGENT, "config"
        )

    log = subprocess.run(
        ["git", "-C", str(ws.root), "log", "-p"], capture_output=True, text=True, check=True
    ).stdout
    assert secret not in log


def test_reading_outside_the_allowlist_is_rejected(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(UnsafePathError):
        ws.read("../outside.txt")
    with pytest.raises(UnsafePathError):
        ws.read(".git/config")


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("requirements.md", ArtifactKind.REQUIREMENTS),
        ("README.md", ArtifactKind.DOC),
        ("design/class.mmd", ArtifactKind.DIAGRAM),
        ("design/sequence-add-task.mmd", ArtifactKind.DIAGRAM),
        ("design/design.json", ArtifactKind.DIAGRAM),
        ("src/todo/service.py", ArtifactKind.CODE),
        ("tests/test_service.py", ArtifactKind.TEST),
        ("tests/fixtures/data.json", ArtifactKind.TEST),
        ("deploy/Dockerfile", ArtifactKind.DEPLOYMENT),
        ("deploy/docker-compose.yml", ArtifactKind.DEPLOYMENT),
        ("pyproject.toml", ArtifactKind.CODE),
        ("src/pyproject.toml", ArtifactKind.CODE),
    ],
)
def test_kind_of_maps_allowed_paths(tmp_path: Path, path: str, kind: ArtifactKind) -> None:
    ws = new_workspace(tmp_path)

    assert ws.kind_of(path) is kind


def test_kind_of_rejects_disallowed_paths(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    with pytest.raises(UnsafePathError):
        ws.kind_of(".git/config")


def test_pyproject_toml_can_be_saved(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)

    commit = ws.save(
        [FileChange(path="pyproject.toml", content='[project]\nname = "todo"\n')], AGENT, "deps"
    )

    assert commit.files == ["pyproject.toml"]
    assert ws.kind_of("pyproject.toml") is ArtifactKind.CODE
