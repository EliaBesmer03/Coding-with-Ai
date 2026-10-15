"""Projects behind the UI: discovery, creation, one cached Workflow per slug."""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aise.store import ProjectInfo, Workspace
from aise.store.errors import StoreError, WorkspaceNotFoundError
from aise.web.agents import phase_agents
from aise.workflow import Workflow

if TYPE_CHECKING:
    from aise.web.app import Settings

SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class ProjectError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class Project:
    slug: str
    workflow: Workflow


class ProjectRegistry:
    def __init__(self, settings: "Settings") -> None:
        self.settings = settings
        self.agents, self.using_stand_ins = phase_agents(stand_in=settings.stand_in)
        self._open: dict[str, Project] = {}

    def list(self) -> list[ProjectInfo]:
        root = self.settings.workspaces
        if not root.is_dir():
            return []
        infos = []
        for directory in sorted(root.iterdir()):
            if directory.is_dir() and SLUG.match(directory.name):
                try:
                    infos.append(Workspace.open(directory).info)
                except (WorkspaceNotFoundError, StoreError):
                    continue
        return infos

    def create(self, name: str, description: str) -> Project:
        slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
        if not slug:
            raise ProjectError(400, "The project name needs at least one letter or digit.")
        root = self.settings.workspaces / slug
        if root.exists():
            raise ProjectError(400, f"A project '{slug}' already exists.")
        self.settings.workspaces.mkdir(parents=True, exist_ok=True)
        workflow = Workflow.create(
            root, name.strip(), description.strip(), agents=self.agents, llm=self.settings.llm
        )
        project = Project(slug=workflow.workspace.info.slug, workflow=workflow)
        self._open[project.slug] = project
        return project

    def get(self, slug: str) -> Project:
        if slug in self._open:
            return self._open[slug]
        root = self.settings.workspaces / slug
        if not SLUG.match(slug) or not root.is_dir():
            raise ProjectError(404, f"There is no project '{slug}'.")
        try:
            workflow = Workflow.open(root, agents=self.agents, llm=self.settings.llm)
        except WorkspaceNotFoundError as exc:
            raise ProjectError(404, f"There is no project '{slug}'.") from exc
        project = Project(slug=slug, workflow=workflow)
        self._open[slug] = project
        return project
