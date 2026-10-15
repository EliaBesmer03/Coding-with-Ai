import subprocess
from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.store.errors import StoreError

AGENT = Author(kind="agent", name="code-agent")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def workspace_with_history(tmp_path: Path, name: str = "Todo") -> Workspace:
    ws = Workspace.create(tmp_path / name.lower(), name=name, description="demo")
    ws.save([FileChange(path="design/class.mmd", content="classDiagram\n")], AGENT, "design")
    ws.save([FileChange(path="src/todo/app.py", content="print('hi')\n")], AGENT, "code")
    return ws


def test_export_copies_artefacts_and_writes_a_history_bundle(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    target = tmp_path / "showcases" / "todo"

    ws.export(target)

    assert (target / "design/class.mmd").read_text() == "classDiagram\n"
    assert (target / "src/todo/app.py").exists()
    assert (target / ".aise/project.toml").exists()
    assert (target / "history.bundle").exists()
    assert not (target / ".git").exists()


def test_cloning_the_bundle_reproduces_the_full_history(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    target = tmp_path / "export"
    ws.export(target)

    clone = tmp_path / "clone"
    git("clone", "--quiet", str(target / "history.bundle"), str(clone))

    assert git("-C", str(clone), "rev-parse", "HEAD") == git(
        "-C", str(ws.root), "rev-parse", "HEAD"
    )
    assert len(git("-C", str(clone), "log", "--oneline").splitlines()) == len(ws.history())


def test_export_into_an_unrelated_non_empty_directory_is_refused(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    target = tmp_path / "busy"
    target.mkdir()
    (target / "thesis.tex").write_text("do not touch")

    with pytest.raises(StoreError, match="not empty"):
        ws.export(target)

    assert [p.name for p in target.iterdir()] == ["thesis.tex"]


def test_export_over_a_different_projects_export_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "showcase"
    workspace_with_history(tmp_path, "Library").export(target)

    with pytest.raises(StoreError, match="library"):
        workspace_with_history(tmp_path, "Todo").export(target)


def test_re_export_replaces_the_previous_export(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    target = tmp_path / "export"
    ws.export(target)
    ws.save([FileChange(path="src/todo/app.py", content=None)], AGENT, "remove app")

    ws.export(target)

    assert not (target / "src/todo/app.py").exists()
    assert (target / "design/class.mmd").exists()


def test_tampered_manifest_cannot_delete_outside_the_export(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    target = tmp_path / "export"
    ws.export(target)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    manifest = target / ".aise" / "exported-files.txt"
    manifest.write_text(manifest.read_text() + "../victim.txt\n")

    with pytest.raises(StoreError, match="manifest"):
        ws.export(target)

    assert victim.read_text() == "keep me"


def test_export_refuses_a_workspace_with_unadopted_hand_edits(tmp_path: Path) -> None:
    ws = workspace_with_history(tmp_path)
    (ws.root / "src/todo/app.py").write_text("print('hand edit')\n")

    with pytest.raises(StoreError, match="uncommitted"):
        ws.export(tmp_path / "export")
