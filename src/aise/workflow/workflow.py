"""The conductor: gated phases, developer approvals and events (see SPEC-workflow.md)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from aise.adapters import LanguageAdapter
from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent, AgentRunner, LLMClient, Message
from aise.core.events import JsonlEventSink, fan_out
from aise.core.llm import create_runner
from aise.store import (
    Adoption,
    ArtifactKind,
    Author,
    Commit,
    FileChange,
    Workspace,
    developer_author,
)
from aise.store.errors import UnsafePathError
from aise.workflow.conversation import ConversationEntry, Conversations
from aise.workflow.errors import GateError, WorkflowBusyError, WorkflowError
from aise.workflow.orchestrator import ChatReply, orchestrator_agent
from aise.workflow.phases import (
    Phase,
    PhaseState,
    Status,
    after_change,
    can_approve,
    can_revise,
    can_start,
    phase_of,
)
from aise.workflow.proposals import (
    Proposal,
    discard_change,
    load_proposal,
    proposal_change,
    proposal_file,
)
from aise.workflow.state import load_state, persist

SYSTEM_AUTHOR = Author(kind="agent", name="aise")
AGENT_LOG = ".aise/logs/agents.jsonl"  # gitignored by the workspace


class PhaseFailedError(WorkflowError):
    """A phase agent failed; the phase is back in its previous status with `last_error`."""


@dataclass
class PhaseContext:
    """Everything a phase agent gets for one operation."""

    workspace: Workspace
    runner: AgentRunner
    adapter: LanguageAdapter
    conversation: list[Message]  # this phase's history before the current request
    author: Author  # who the agent commits as, e.g. "design-agent"
    conversation_entries: list[ConversationEntry] = field(default_factory=list)
    developer: Author = field(default_factory=developer_author)
    phases: Mapping[Phase, PhaseState] = field(default_factory=dict)  # read-only snapshot


class PhaseOutcome(BaseModel):
    summary: str  # shown to the developer: what was produced and why
    commit: Commit | None = None
    questions: list[str] = []  # non-empty → the phase waits for the developer's answers
    proposal: Proposal | None = None  # a change prepared but not committed; developer decides


class PhaseAgent(Protocol):
    phase: Phase

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome: ...
    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome: ...
    async def discuss(self, ctx: PhaseContext, message: str) -> str: ...


@runtime_checkable
class Reviews(Protocol):
    """Phase agents that can review their own artefacts and propose improvements."""

    async def review(self, ctx: PhaseContext) -> PhaseOutcome: ...


@runtime_checkable
class AcceptsProposals(Protocol):
    """Phase agents whose revisions are proposals implement this too."""

    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome: ...


@runtime_checkable
class GuardsApproval(Protocol):
    """Optional pure, synchronous validation immediately before phase approval."""

    def validate_approval(self, ctx: PhaseContext) -> None: ...


@runtime_checkable
class HandsOffFixes(Protocol):
    """A phase agent whose persisted product-fix evidence may seed a P4 revision."""

    def code_fix_instruction(self, ctx: PhaseContext, diagnosis_id: str) -> str: ...


EventKind = Literal["phase", "agent", "commit", "stale", "error", "proposal"]


class WorkflowEvent(BaseModel):
    kind: EventKind
    phase: Phase | None = None
    payload: dict[str, Any] = {}
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowStatus(BaseModel):
    phases: dict[Phase, PhaseState]
    busy: bool


EventSink = Callable[[WorkflowEvent], None]


class Workflow:
    def __init__(
        self,
        workspace: Workspace,
        agents: Mapping[Phase, PhaseAgent],
        runner: AgentRunner | None,
        adapter: LanguageAdapter,
        developer: Author,
        llm: LLMClient | None = None,
    ) -> None:
        self.workspace = workspace
        self.agents = dict(agents)
        # default: agent events go to subscribers (as kind="agent") and to the JSONL log
        self.runner = runner or create_runner(
            events=fan_out(self._forward, JsonlEventSink(workspace.root / AGENT_LOG)), llm=llm
        )
        self.adapter = adapter
        self.developer = developer
        self.state = load_state(workspace)
        self.conversations = Conversations(workspace)
        self._sinks: list[EventSink] = []
        self._lock = asyncio.Lock()

    @classmethod
    def create(
        cls,
        root: Path,
        name: str,
        description: str,
        agents: Mapping[Phase, PhaseAgent],
        runner: AgentRunner | None = None,
        adapter: LanguageAdapter | None = None,
        developer: Author | None = None,
        llm: LLMClient | None = None,
    ) -> "Workflow":
        adapter = adapter or PythonAdapter()
        workspace = Workspace.create(root, name, description, extractors=_extractors(adapter))
        workflow = cls(workspace, agents, runner, adapter, developer or developer_author(), llm)
        workflow.state.last_seen_sha = workspace.history(limit=1)[0].sha
        workflow._persist(SYSTEM_AUTHOR, "Initialise workflow")
        return workflow

    @classmethod
    def open(
        cls,
        root: Path,
        agents: Mapping[Phase, PhaseAgent],
        runner: AgentRunner | None = None,
        adapter: LanguageAdapter | None = None,
        developer: Author | None = None,
        llm: LLMClient | None = None,
    ) -> "Workflow":
        adapter = adapter or PythonAdapter()
        workspace = Workspace.open(root, extractors=_extractors(adapter))
        workflow = cls(workspace, agents, runner, adapter, developer or developer_author(), llm)
        workflow._recover_interrupted()
        return workflow

    def _recover_interrupted(self) -> None:
        """A phase still 'working' on open was cut off by a server stop (no run survives a
        restart); found in the habit-tracker walkthrough, where it could never be started or
        revised again. It returns to review if its artefacts exist, else to not started."""
        interrupted = [p for p, s in self.state.phases.items() if s.status is Status.WORKING]
        if not interrupted:
            return
        for phase in interrupted:
            state = self.state.phases[phase]
            kinds = [kind for kind in ArtifactKind if phase_of(kind) is phase]
            has_output = any(self.workspace.files(kind) for kind in kinds)
            state.status = Status.IN_REVIEW if has_output else Status.NOT_STARTED
            state.last_error = (
                "interrupted: aise stopped while this phase was running; nothing of that run "
                "was kept. Try again."
            )
        self._persist(SYSTEM_AUTHOR, "Recover phases interrupted by a server stop")

    # --- queries -------------------------------------------------------------------

    def status(self) -> WorkflowStatus:
        phases = {p: s.model_copy(deep=True) for p, s in self.state.phases.items()}
        return WorkflowStatus(phases=phases, busy=self._lock.locked())

    def proposal(self, phase: Phase) -> Proposal | None:
        """The proposal waiting for the developer, if any."""
        return load_proposal(self.workspace, phase)

    def subscribe(self, sink: EventSink) -> Callable[[], None]:
        self._sinks.append(sink)
        return lambda: self._sinks.remove(sink)

    # --- UI actions ----------------------------------------------------------------

    async def start(self, phase: Phase) -> PhaseOutcome:
        async with self._operation():
            return await self._start(phase)

    async def revise(self, phase: Phase, instruction: str) -> PhaseOutcome:
        async with self._operation():
            return await self._revise(phase, instruction)

    async def approve(self, phase: Phase, author: Author | None = None) -> Commit:
        """Only the developer approves (UI action); never exposed to the orchestrator."""
        async with self._operation():
            _refuse_if(can_approve(self.state.phases, phase))
            state = self.state.phases[phase]
            guard = self.agents[phase]
            if isinstance(guard, GuardsApproval):
                try:
                    guard.validate_approval(self._context(phase))
                except GateError:
                    raise
                except Exception as exc:
                    raise self._phase_failure(
                        phase, state.status, exc, reason=f"{phase} approval validation failed"
                    ) from exc
            author = author or self.developer
            artefacts_sha = self.workspace.history(limit=1)[0].sha
            state.status = Status.APPROVED
            state.approved_sha = artefacts_sha
            state.approved_by = author.name
            state.approved_at = datetime.now(UTC)
            state.stale_reason = None
            state.last_error = None
            # a later phase that has not started yet failed on the inputs approved now changed;
            # its old error would read as a failure of the new inputs (tic-tac-toe walkthrough)
            for later in list(Phase)[list(Phase).index(phase) + 1 :]:
                if self.state.phases[later].status is Status.NOT_STARTED:
                    self.state.phases[later].last_error = None
            commit = self._persist(author, f"Approve {phase} (artefacts at {artefacts_sha[:7]})")
            assert commit is not None  # the status always changes
            self._emit("phase", phase, status=Status.APPROVED.value, by=author.name)
            return commit

    async def send_to_code(self, diagnosis_id: str, source: Phase = Phase.TESTS) -> PhaseOutcome:
        """Developer action: turn persisted P5/P6 product-fix evidence into a P4 revision."""
        async with self._operation():
            _refuse_if(can_revise(self.state.phases, Phase.CODE))
            if source not in (Phase.TESTS, Phase.DEPLOYMENT):
                raise WorkflowError(f"the {source} phase cannot hand off a product fix")
            handing_off = self.agents.get(source)
            target = self.agents.get(Phase.CODE)
            if not isinstance(handing_off, HandsOffFixes):
                raise WorkflowError(f"the {source} agent cannot hand off a product fix")
            if target is None:
                raise WorkflowError("there is no code agent to receive a product fix")
            instruction = handing_off.code_fix_instruction(self._context(source), diagnosis_id)
            self.conversations.append(
                Phase.CODE,
                "user",
                f"Product fix handed off from {source} diagnosis {diagnosis_id}:\n{instruction}",
                author=self.developer.name,
            )
            return await self._run(
                Phase.CODE,
                None,
                lambda agent, ctx: agent.revise(ctx, instruction),
            )

    async def accept_proposal(self, phase: Phase, option: int) -> PhaseOutcome:
        """Only the developer accepts (UI action); never exposed to the orchestrator."""
        async with self._operation():
            proposal = self._pending(phase)
            if not 0 <= option < len(proposal.options):
                raise GateError(f"the proposal for {phase} has no option {option}")
            accepting = self.agents[phase]
            if not isinstance(accepting, AcceptsProposals):
                raise WorkflowError(f"the {phase} agent cannot accept proposals")
            title = proposal.options[option].title
            outcome = await self._run(
                phase,
                f"Accept proposal: {title}",
                lambda _, ctx: accepting.accept(ctx, proposal, option),
            )
            remaining = proposal.model_copy(
                update={"options": [o for i, o in enumerate(proposal.options) if i != option]}
            )
            self._store_proposal(phase, remaining if remaining.options else None, "accepted")
            return outcome

    async def propose(self, phase: Phase, proposal: Proposal, request: str) -> None:
        """Store a proposal prepared outside the phase agent (P7 drift repair).

        The developer still accepts or discards it; accepting runs the phase agent's `accept`.
        """
        async with self._operation():
            _refuse_if(can_revise(self.state.phases, phase))
            if self.state.phases[phase].proposal_id is not None:
                raise GateError(f"{phase} already has a pending proposal; accept or discard it")
            if proposal.phase is not phase:
                raise WorkflowError(f"the proposal belongs to {proposal.phase}, not {phase}")
            self.conversations.append(phase, "user", request, author=self.developer.name)
            self.conversations.append(phase, "assistant", proposal.summary, author="maintenance")
            self._store_proposal(phase, proposal, "ready")

    async def clear_drift_suspicion(self, reason: str) -> bool:
        """Drop the design's drift mark once P7 found code and design in sync."""
        async with self._operation():
            design = self.state.phases[Phase.DESIGN]
            if design.drift_suspected is None:
                return False
            design.drift_suspected = None
            self._persist(SYSTEM_AUTHOR, f"Clear drift suspicion ({reason})")
            self._emit("phase", Phase.DESIGN, status=design.status.value)
            return True

    async def ask(self, phase: Phase, message: str) -> str:
        """The developer asks a phase agent directly (e.g. about a diagram element)."""
        async with self._operation():
            reply = await self._ask(phase, message)
            self._persist(SYSTEM_AUTHOR, f"Question to the {phase} agent")
            return reply

    async def review(self, phase: Phase) -> PhaseOutcome:
        """The developer asks the phase agent to review its artefacts (UI action)."""
        async with self._operation():
            _refuse_if(can_revise(self.state.phases, phase))
            reviewer = self.agents[phase]
            if not isinstance(reviewer, Reviews):
                raise WorkflowError(f"the {phase} agent cannot review its artefacts")
            return await self._run(
                phase, "Review your artefacts.", lambda _, ctx: reviewer.review(ctx)
            )

    async def discard_proposal(self, phase: Phase) -> None:
        """Only the developer discards (UI action); no artefact changes."""
        async with self._operation():
            self._pending(phase)
            self.conversations.append(
                phase, "user", "Discard the proposal.", author=self.developer.name
            )
            self._store_proposal(phase, None, "discarded")

    async def chat(self, message: str, focus: Phase | None = None) -> ChatReply:
        """Free text from the developer → the orchestrator agent decides what to do."""
        async with self._operation():
            actions: list[str] = []
            try:
                result = await self.runner.run(
                    orchestrator_agent(self, actions),
                    message,
                    history=self.conversations.read("orchestrator"),
                    project_name=self.workspace.info.name,
                    focus=f"the {focus} phase" if focus else "the project overview",
                )
            except Exception as exc:
                self._emit("error", focus, message=f"{type(exc).__name__}: {exc}")
                raise WorkflowError(f"the orchestrator failed: {exc}") from exc
            self.conversations.append("orchestrator", "user", message, author=self.developer.name)
            self.conversations.append("orchestrator", "assistant", result.output, "orchestrator")
            self._persist(SYSTEM_AUTHOR, "Chat with the orchestrator")
            return ChatReply(text=result.output, actions=actions)

    async def save_edit(self, changes: list[FileChange]) -> Commit:
        """The developer's edits from the UI: a developer commit, then stale/drift marks."""
        async with self._operation():
            commit = self.workspace.save(changes, self.developer, "Edit in aise")
            self._emit("commit", None, sha=commit.sha, files=commit.files)
            if self._check_changes():
                self._persist(SYSTEM_AUTHOR, "Mark phases affected by edits")
            return commit

    async def sync_hand_edits(self) -> Adoption | None:
        """Adopt the developer's hand edits as their commit, then mark stale phases/drift."""
        async with self._operation():
            adoption = self.workspace.adopt_changes(self.developer, "Adopt hand edits")
            if adoption.commit is None:
                return None
            self._emit("commit", None, sha=adoption.commit.sha, files=adoption.commit.files)
            if self._check_changes():
                self._persist(SYSTEM_AUTHOR, "Mark phases affected by hand edits")
            return adoption

    # --- internals (unlocked; also used by the orchestrator's tools) -------------------

    async def _start(self, phase: Phase) -> PhaseOutcome:
        _refuse_if(can_start(self.state.phases, phase))
        return await self._run(phase, None, lambda agent, ctx: agent.draft(ctx))

    async def _revise(self, phase: Phase, instruction: str) -> PhaseOutcome:
        _refuse_if(can_revise(self.state.phases, phase))
        return await self._run(
            phase, instruction, lambda agent, ctx: agent.revise(ctx, instruction)
        )

    async def _run(
        self,
        phase: Phase,
        instruction: str | None,
        call: Callable[[PhaseAgent, PhaseContext], Awaitable[PhaseOutcome]],
    ) -> PhaseOutcome:
        state = self.state.phases[phase]
        previous = state.status
        if instruction is not None:
            self.conversations.append(phase, "user", instruction, author=self.developer.name)
        ctx = self._context(phase, current_request=instruction is not None)
        self._set_status(phase, Status.WORKING)
        try:
            outcome = await call(self.agents[phase], ctx)
        except Exception as exc:
            raise self._phase_failure(phase, previous, exc) from exc

        self.conversations.append(phase, "assistant", outcome.summary, author=ctx.author.name)
        if outcome.proposal is not None:
            self._store_proposal(phase, outcome.proposal, "ready")
        if outcome.commit is not None:
            self._emit("commit", phase, sha=outcome.commit.sha, files=outcome.commit.files)
        state.last_error = None
        state.questions = outcome.questions
        self._check_changes()
        self._set_status(phase, Status.NEEDS_INPUT if outcome.questions else Status.IN_REVIEW)
        return outcome

    def _check_changes(self) -> bool:
        """Apply stale/drift rules for artefact commits since `last_seen_sha`; True if any."""
        if self.state.last_seen_sha is None:  # state from before tracking: start from here
            self.state.last_seen_sha = self.workspace.history(limit=1)[0].sha
            return False
        new_commits = []
        for commit in self.workspace.history(limit=500):
            if commit.sha == self.state.last_seen_sha:
                break
            new_commits.append(commit)
        if not new_commits:
            return False
        self.state.last_seen_sha = new_commits[0].sha
        changed_any = False
        for commit in reversed(new_commits):  # oldest first
            for phase, files in self._files_by_phase(commit.files).items():
                before = self.state.phases
                after = after_change(
                    before, phase, commit.sha, files, by_hand=commit.author.kind == "developer"
                )
                for affected in Phase:
                    old, new = before[affected], after[affected]
                    if new.status is Status.STALE and old.status is not Status.STALE:
                        self._emit("stale", affected, reason=_dump(new.stale_reason))
                        changed_any = True
                    if new.drift_suspected is not None and old.drift_suspected is None:
                        self._emit("stale", affected, drift=_dump(new.drift_suspected))
                        changed_any = True
                self.state.phases = after
        return changed_any

    def _files_by_phase(self, files: list[str]) -> dict[Phase, list[str]]:
        grouped: dict[Phase, list[str]] = {}
        for path in files:
            try:
                phase = phase_of(self.workspace.kind_of(path))
            except UnsafePathError:
                continue  # workflow state, gitkeeps and other non-artefacts
            if phase is not None:
                grouped.setdefault(phase, []).append(path)
        return grouped

    async def _ask(self, phase: Phase, message: str) -> str:
        """Ask a phase agent; it changes nothing. Both sides go into the phase conversation."""
        self.conversations.append(phase, "user", message, author=self.developer.name)
        try:
            reply = await self.agents[phase].discuss(
                self._context(phase, current_request=True), message
            )
        except Exception:
            self._persist(SYSTEM_AUTHOR, f"Question to {phase} failed")
            raise
        self.conversations.append(phase, "assistant", reply, author=f"{phase}-agent")
        return reply

    def _pending(self, phase: Phase) -> Proposal:
        proposal = load_proposal(self.workspace, phase)
        if proposal is None or self.state.phases[phase].proposal_id != proposal.id:
            raise GateError(f"{phase} has no pending proposal")
        return proposal

    def _store_proposal(self, phase: Phase, proposal: Proposal | None, what: str) -> None:
        """Replace (or remove) the phase's pending proposal, committed with the state."""
        self.state.phases[phase].proposal_id = proposal.id if proposal else None
        extra = []
        if proposal is not None:
            extra.append(proposal_change(proposal))
        elif (self.workspace.root / proposal_file(phase)).exists():
            extra.append(discard_change(phase))
        self._persist(SYSTEM_AUTHOR, f"{phase} proposal {what}", extra)
        self._emit("proposal", phase, status=what, id=proposal.id if proposal else None)

    def _context(self, phase: Phase, *, current_request: bool = False) -> PhaseContext:
        conversation = self.conversations.read(phase)
        if current_request:
            conversation = conversation[:-1]
        return PhaseContext(
            workspace=self.workspace,
            runner=self.runner,
            adapter=self.adapter,
            conversation=conversation,
            author=Author(kind="agent", name=f"{phase}-agent"),
            conversation_entries=self.conversations.entries(phase),
            developer=self.developer,
            phases={p: s.model_copy(deep=True) for p, s in self.state.phases.items()},
        )

    def _set_status(self, phase: Phase, status: Status) -> None:
        self.state.phases[phase].status = status
        self._persist(SYSTEM_AUTHOR, f"{phase} -> {status}")
        self._emit("phase", phase, status=status.value)

    def _phase_failure(
        self, phase: Phase, previous: Status, exc: Exception, reason: str | None = None
    ) -> PhaseFailedError:
        state = self.state.phases[phase]
        state.status = previous
        state.last_error = f"{type(exc).__name__}: {exc}"
        commit_reason = reason or f"{phase} failed"
        self._persist(SYSTEM_AUTHOR, f"{commit_reason} ({type(exc).__name__})")
        self._emit("error", phase, message=state.last_error)
        return PhaseFailedError(f"{phase} failed: {exc}")

    def _persist(
        self, author: Author, reason: str, extra: list[FileChange] | None = None
    ) -> Commit | None:
        return persist(self.workspace, self.state, self.conversations, author, reason, extra)

    def _forward(self, event: AgentEvent) -> None:
        self._publish(WorkflowEvent(kind="agent", payload=event.model_dump(mode="json")))

    def _emit(self, kind: EventKind, phase: Phase | None, **payload: Any) -> None:
        self._publish(WorkflowEvent(kind=kind, phase=phase, payload=payload))

    def _publish(self, event: WorkflowEvent) -> None:
        for sink in list(self._sinks):
            sink(event)

    @asynccontextmanager
    async def _operation(self) -> AsyncIterator[None]:
        if self._lock.locked():
            raise WorkflowBusyError("another operation is still running for this project")
        async with self._lock:
            yield


def _dump(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json") if model is not None else None


def _refuse_if(reason: str | None) -> None:
    if reason is not None:
        raise GateError(reason)


def _extractors(adapter: LanguageAdapter) -> dict[ArtifactKind, LanguageAdapter]:
    return {ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter}
