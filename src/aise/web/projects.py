"""Projects behind the UI: discovery, creation, one cached Workflow per slug, and the one
background operation each project may have running."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from aise.store import ProjectInfo, Workspace
from aise.store.errors import StoreError, WorkspaceNotFoundError
from aise.web.agents import phase_agents
from aise.workflow import Workflow, WorkflowBusyError, WorkflowEvent

if TYPE_CHECKING:
    from aise.web.app import Settings

SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
log = logging.getLogger("aise.web")


class ProjectError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class Project:
    slug: str
    workflow: Workflow
    operation: "asyncio.Task[Any] | None" = field(default=None, repr=False)
    listeners: "set[asyncio.Queue[WorkflowEvent]]" = field(default_factory=set, repr=False)

    def __post_init__(self) -> None:
        self.workflow.subscribe(self.publish)

    def publish(self, event: WorkflowEvent) -> None:
        """Fan a workflow event out to every connected browser (SSE)."""
        for queue in list(self.listeners):
            if queue.full():  # a stalled client must not grow memory without bound
                queue.get_nowait()
            queue.put_nowait(event)

    def busy(self) -> bool:
        return self.workflow.status().busy or (
            self.operation is not None and not self.operation.done()
        )

    def ensure_idle(self) -> None:
        if self.busy():
            raise WorkflowBusyError("another operation is still running for this project")

    def run(self, work: Callable[[], Awaitable[Any]]) -> None:
        """Start a long operation in the background; its outcome arrives as workflow events."""
        self.ensure_idle()

        async def guarded() -> None:
            try:
                await work()
            except Exception:  # already reported as a workflow error event / last_error
                log.info("background operation for %s ended with an error", self.slug)

        self.operation = asyncio.create_task(guarded())

    async def wait(self) -> None:
        if self.operation is not None:
            await self.operation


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
