"""Projects behind the UI: discovery, creation, one cached Workflow per slug, and the one
background operation each project may have running."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from aise.store import ProjectInfo, Workspace
from aise.store.errors import StoreError, WorkspaceNotFoundError
from aise.web.agents import phase_agents
from aise.workflow import Phase, Workflow, WorkflowBusyError, WorkflowError, WorkflowEvent

if TYPE_CHECKING:
    from aise.web.app import Settings

SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
log = logging.getLogger("aise.web")
Signal = Literal["chat", "rail"]  # UI-only refresh signals besides workflow events
Item = WorkflowEvent | Signal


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
    listeners: "set[asyncio.Queue[Item]]" = field(default_factory=set, repr=False)
    pending_message: str | None = None  # chat message the orchestrator is working on
    last_actions: list[str] = field(default_factory=list)
    chat_error: str | None = None
    maintenance_note: str | None = None  # last P7 action result or error, shown in its tab
    # what the running operation is, since when, and the latest agent event (progress card)
    operation_label: str | None = None
    operation_started: datetime | None = None
    last_event: WorkflowEvent | None = None
    # the operation whose work has finished (it may still be unwinding inside asyncio)
    _finished: "asyncio.Task[Any] | None" = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.workflow.subscribe(self.publish)

    def publish(self, item: Item) -> None:
        """Fan a workflow event (or UI signal) out to every connected browser (SSE)."""
        if isinstance(item, WorkflowEvent) and item.kind not in ("phase", "commit", "stale"):
            self.last_event = item
        for queue in list(self.listeners):
            if queue.full():  # a stalled client must not grow memory without bound
                queue.get_nowait()
            queue.put_nowait(item)

    def start_chat(self, message: str, focus: Phase | None) -> None:
        self.ensure_idle()
        self.pending_message, self.chat_error = message, None
        self.run(lambda: self._chat(message, focus), "Answering in the project conversation")

    async def _chat(self, message: str, focus: Phase | None) -> None:
        try:
            reply = await self.workflow.chat(message, focus)
            self.last_actions = reply.actions
        except WorkflowError as exc:
            self.chat_error = f"Your message could not be answered: {exc}"
            self.last_actions = []
        finally:
            self.pending_message = None
            self.publish("chat")

    def busy(self) -> bool:
        operation = self.operation
        running = operation is not None and not operation.done() and operation is not self._finished
        return self.workflow.status().busy or running

    def ensure_idle(self) -> None:
        if self.busy():
            raise WorkflowBusyError("another operation is still running for this project")

    def run(self, work: Callable[[], Awaitable[Any]], label: str | None = None) -> None:
        """Start a long operation in the background; its outcome arrives as workflow events."""
        self.ensure_idle()
        self.operation_label = label
        self.operation_started = datetime.now(UTC)
        self.last_event = None

        async def guarded() -> None:
            try:
                await work()
            except Exception:  # already reported as a workflow error event / last_error
                log.info("background operation for %s ended with an error", self.slug)
            finally:
                # The last phase event was sent while this still counted as running; tell the
                # browsers once more now that the project is idle (progress card, buttons).
                self._finished = self.operation
                self.publish("rail")

        self.operation = asyncio.create_task(guarded())

    async def wait(self) -> None:
        if self.operation is not None:
            await self.operation


class ProjectRegistry:
    def __init__(self, settings: "Settings") -> None:
        self.settings = settings
        self.agents, self.stand_in_phases = phase_agents(stand_in=settings.stand_in)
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
