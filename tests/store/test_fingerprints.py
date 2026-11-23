"""Shared fingerprints (P5/P6) and the developer-local deployment secret paths."""

import hashlib
import os
from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.store import (
    ArtifactKind,
    Author,
    FileChange,
    FingerprintError,
    Workspace,
    canonical_json_sha256,
    file_set_sha256,
    read_regular,
    read_tree,
)
from aise.store.errors import UnsafePathError
from aise.store.paths import classify, is_local_secret

AGENT = Author(kind="agent", name="deployment-agent")


def _reference(files: dict[str, bytes]) -> str:
    """The P5 file-set algorithm, written out independently."""
    digest = hashlib.sha256()
    for path, content in sorted(files.items(), key=lambda item: item[0].encode()):
        digest.update(path.encode() + b"\0" + len(content).to_bytes(8, "big") + content)
    return digest.hexdigest()


def test_file_set_hash_is_path_bound_and_order_independent() -> None:
    files = {"src/b.py": b"b\r\n", "src/a.py": b"a\n"}
    assert file_set_sha256(files) == _reference(files)
    assert file_set_sha256(dict(reversed(files.items()))) == file_set_sha256(files)
    assert file_set_sha256({"src/a.py": b"b\r\n", "src/b.py": b"a\n"}) != file_set_sha256(files)


def test_file_set_hash_keeps_line_endings() -> None:
    assert file_set_sha256({"a": b"x\n"}) != file_set_sha256({"a": b"x\r\n"})


@pytest.mark.parametrize("path", ["", "/abs", "a/../b", "a//b", ".git/config", "a\\b"])
def test_file_set_hash_refuses_unsafe_paths(path: str) -> None:
    with pytest.raises(FingerprintError):
        file_set_sha256({path: b""})


def test_canonical_json_is_key_order_independent() -> None:
    class Model(BaseModel):
        b: int
        a: str

    expected = hashlib.sha256(b'{"a":"x","b":1}').hexdigest()
    assert canonical_json_sha256(Model(b=1, a="x")) == expected


def test_p5_reexports_the_same_algorithm() -> None:
    from aise.phases.testing import canonical_sha256, fingerprint

    files = {"src/x.py": b"print(1)\n"}
    assert fingerprint(files) == file_set_sha256(files)

    class Model(BaseModel):
        value: int

    assert canonical_sha256(Model(value=3)) == canonical_json_sha256(Model(value=3))


def test_read_tree_refuses_symlinks(tmp_path: Path) -> None:
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "Dockerfile").write_bytes(b"FROM x\n")
    assert read_tree(tmp_path, "deploy") == {"deploy/Dockerfile": b"FROM x\n"}
    assert read_tree(tmp_path, "missing") == {}
    os.symlink("/etc/hosts", tmp_path / "deploy" / "link")
    with pytest.raises(FingerprintError, match="symbolic link"):
        read_tree(tmp_path, "deploy")
    with pytest.raises(FingerprintError, match="symbolic link"):
        read_regular(tmp_path, "deploy/link")
    with pytest.raises(FingerprintError, match="missing"):
        read_regular(tmp_path, "deploy/none")


@pytest.mark.parametrize(
    "path",
    [
        "deploy/.env",
        "deploy/config.env",
        "deploy/secrets/tls.key",
        "deploy/SECRETS/x",
        "DEPLOY/.ENV",
    ],
)
def test_local_secret_paths_are_refused(path: str) -> None:
    assert is_local_secret(path)
    with pytest.raises(UnsafePathError, match="developer-local"):
        classify(path)


def test_deployment_files_stay_allowed() -> None:
    for path in ["deploy/.env.example", "deploy/config.env.example", "deploy/Dockerfile"]:
        assert classify(path) is ArtifactKind.DEPLOYMENT


def test_workspace_never_commits_local_secrets(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Demo", description="d")
    assert "deploy/.env" in (ws.root / ".gitignore").read_text()
    with pytest.raises(UnsafePathError):
        ws.save([FileChange(path="deploy/.env", content="KEY=1\n")], AGENT, "x")
    (ws.root / "deploy" / "secrets").mkdir()
    (ws.root / "deploy" / "secrets" / "tls.key").write_text("secret")
    (ws.root / "deploy" / "config.env").write_text("A=1\n")
    assert ws.uncommitted_changes() == []  # gitignored
    adoption = ws.adopt_changes(AGENT, "adopt")
    assert adoption.commit is None
