"""Proposals: changes an agent prepared but the developer has not accepted yet (P3, later P7).

At most one proposal per phase, stored in `.aise/proposals/<phase>.json` and committed with the
workflow state. The payload is phase-specific (e.g. design edits); only the phase agent knows
how to turn it into a commit."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from aise.store import FileChange, Workspace
from aise.workflow.errors import WorkflowError
from aise.workflow.phases import Phase


class ProposalOption(BaseModel):
    title: str
    explanation: str = ""
    impact_text: str = ""  # what accepting changes, for the developer
    payload: dict[str, Any] = {}  # phase-specific, read by the phase agent's `accept`


class Proposal(BaseModel):
    id: str
    phase: Phase
    summary: str
    created: datetime
    base_sha: str  # workspace HEAD the options were computed against
    options: list[ProposalOption]


def proposal_file(phase: Phase) -> str:
    return f".aise/proposals/{phase.value}.json"


def new_proposal(
    workspace: Workspace, phase: Phase, summary: str, options: list[ProposalOption]
) -> Proposal:
    return Proposal(
        id=uuid4().hex[:12],
        phase=phase,
        summary=summary,
        created=datetime.now(UTC),
        base_sha=workspace.history(limit=1)[0].sha,
        options=options,
    )


def proposal_change(proposal: Proposal) -> FileChange:
    return FileChange(
        path=proposal_file(proposal.phase), content=proposal.model_dump_json(indent=2) + "\n"
    )


def discard_change(phase: Phase) -> FileChange:
    return FileChange(path=proposal_file(phase), content=None)


def load_proposal(workspace: Workspace, phase: Phase) -> Proposal | None:
    path = workspace.root / proposal_file(phase)
    if not path.is_file():
        return None
    try:
        return Proposal.model_validate_json(path.read_text())
    except ValidationError as exc:
        raise WorkflowError(f"{proposal_file(phase)} is corrupted: {exc}") from exc
