from pathlib import Path

from aise.store import Author, Workspace
from aise.workflow import Phase
from aise.workflow.proposals import (
    Proposal,
    ProposalOption,
    discard_change,
    load_proposal,
    new_proposal,
    proposal_change,
)

SYSTEM = Author(kind="agent", name="aise")


def workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "ws", name="Todo", description="todo app")


def proposal(ws: Workspace) -> Proposal:
    return new_proposal(
        ws,
        Phase.DESIGN,
        "Rename Task",
        [
            ProposalOption(
                title="Rename Task to TodoItem",
                explanation="Clearer name",
                impact_text="class:Task → class:TodoItem",
                payload={"edits": [{"op": "rename_class", "old": "Task", "new": "TodoItem"}]},
            )
        ],
    )


def test_a_proposal_round_trips_through_its_system_file(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    original = proposal(ws)

    commit = ws.save_system([proposal_change(original)], SYSTEM, "proposal")

    assert commit.files == [".aise/proposals/design.json"]
    assert load_proposal(ws, Phase.DESIGN) == original
    assert original.base_sha == ws.history(limit=2)[1].sha  # HEAD before the proposal commit
    assert len(original.id) == 12


def test_discarding_removes_the_file(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    ws.save_system([proposal_change(proposal(ws))], SYSTEM, "proposal")

    ws.save_system([discard_change(Phase.DESIGN)], SYSTEM, "discard")

    assert load_proposal(ws, Phase.DESIGN) is None


def test_no_proposal_file_means_none(tmp_path: Path) -> None:
    assert load_proposal(workspace(tmp_path), Phase.CODE) is None
