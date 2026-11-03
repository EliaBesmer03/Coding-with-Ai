"""Workflow state in `.aise/workflow.json`, committed via `Workspace.save_system`."""

from pydantic import BaseModel, Field, ValidationError

from aise.store import Author, Commit, FileChange, Workspace
from aise.store.errors import NothingToCommitError
from aise.workflow.conversation import Conversations
from aise.workflow.errors import WorkflowError
from aise.workflow.phases import Phase, PhaseState, initial_states

STATE_FILE = ".aise/workflow.json"


class WorkflowState(BaseModel):
    version: int = 1
    phases: dict[Phase, PhaseState] = Field(default_factory=initial_states)
    last_seen_sha: str | None = None  # newest commit already checked for stale marks


def load_state(workspace: Workspace) -> WorkflowState:
    path = workspace.root / STATE_FILE
    if not path.exists():
        return WorkflowState()
    try:
        return WorkflowState.model_validate_json(path.read_text())
    except ValidationError as exc:
        raise WorkflowError(f"{STATE_FILE} is corrupted and was not loaded: {exc}") from exc


def persist(
    workspace: Workspace,
    state: WorkflowState,
    conversations: Conversations,
    author: Author,
    reason: str,
    extra: list[FileChange] | None = None,
) -> Commit | None:
    """Commit the state, pending conversation lines and `extra` system files (proposals)
    together; None if nothing changed."""
    changes = [
        FileChange(path=STATE_FILE, content=state.model_dump_json(indent=2) + "\n"),
        *conversations.pending_changes(),
        *(extra or []),
    ]
    try:
        commit = workspace.save_system(changes, author, reason)
    except NothingToCommitError:
        return None
    conversations.clear_pending()
    return commit
