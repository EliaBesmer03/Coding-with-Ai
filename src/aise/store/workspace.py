"""One developed project = one workspace = one git repository (see SPEC-artifact-store.md)."""

import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from aise.store import git
from aise.store.errors import NothingToCommitError, StoreError, WorkspaceNotFoundError
from aise.store.models import Author, Commit, FileChange, ProjectInfo

PROJECT_FILE = ".aise/project.toml"
SYSTEM_AUTHOR = Author(kind="agent", name="aise")
SKELETON_DIRS = ("design", "src", "tests", "deploy")
GITIGNORE = """\
# derived by aise
.aise/trace.json
.aise/logs/
# python
__pycache__/
.pytest_cache/
.venv/
"""


class Workspace:
    def __init__(self, root: Path, info: ProjectInfo) -> None:
        self.root = root
        self.info = info

    @classmethod
    def create(cls, root: Path, name: str, description: str) -> "Workspace":
        if root.exists() and any(root.iterdir()):
            raise StoreError(f"{root} is not empty; refusing to create a workspace there")
        root.mkdir(parents=True, exist_ok=True)
        root = root.resolve()
        info = ProjectInfo(
            name=name, slug=_slugify(name), description=description, created=datetime.now(UTC)
        )
        (root / ".aise").mkdir()
        (root / PROJECT_FILE).write_text(_project_toml(info))
        (root / ".gitignore").write_text(GITIGNORE)
        for directory in SKELETON_DIRS:
            (root / directory).mkdir()
            (root / directory / ".gitkeep").touch()

        git.run_git(root, "init", "--quiet", "-b", "main")
        git.run_git(root, "add", "--all")
        git.commit(root, SYSTEM_AUTHOR, f"Create workspace for {name}")
        return cls(root, info)

    @classmethod
    def open(cls, root: Path) -> "Workspace":
        root = root.resolve()
        project_file = root / PROJECT_FILE
        if not (root / ".git").is_dir() or not project_file.is_file():
            raise WorkspaceNotFoundError(f"{root} is not an aise workspace")
        info = ProjectInfo.model_validate(tomllib.loads(project_file.read_text()))
        return cls(root, info)

    def read(self, path: str) -> str:
        return (self.root / path).read_text()

    def save(self, changes: list[FileChange], author: Author, reason: str) -> Commit:
        for change in changes:
            target = self.root / change.path
            if change.content is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(change.content)

        paths = [change.path for change in changes]
        git.run_git(self.root, "add", "--all", "--", *paths)
        if not git.run_git(self.root, "diff", "--cached", "--name-only").strip():
            raise NothingToCommitError(f"'{reason}' changes nothing")
        git.commit(self.root, author, reason)
        return self.history(limit=1)[0]

    def history(self, path: str | None = None, limit: int = 50) -> list[Commit]:
        return git.log(self.root, path, limit)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "project"


def _project_toml(info: ProjectInfo) -> str:
    # json.dumps produces valid TOML basic strings for the values we store
    return (
        f"name = {json.dumps(info.name)}\n"
        f"slug = {json.dumps(info.slug)}\n"
        f"description = {json.dumps(info.description)}\n"
        f"created = {info.created.isoformat()}\n"
        f"language = {json.dumps(info.language)}\n"
    )
