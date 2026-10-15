from pathlib import Path

import pytest

from aise.core import Message
from aise.store import Author, Workspace
from aise.workflow.conversation import Conversations
from aise.workflow.errors import WorkflowError
from aise.workflow.phases import Phase, Status
from aise.workflow.state import STATE_FILE, WorkflowState, load_state, persist

SYSTEM = Author(kind="agent", name="aise")


def new_workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "ws", name="Todo", description="todo app")


def test_missing_state_file_gives_the_initial_state(tmp_path: Path) -> None:
    state = load_state(new_workspace(tmp_path))

    assert state == WorkflowState()
    assert all(p.status is Status.NOT_STARTED for p in state.phases.values())


def test_state_round_trips_through_a_commit(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    state = WorkflowState()
    state.phases[Phase.REQUIREMENTS].status = Status.IN_REVIEW
    state.phases[Phase.REQUIREMENTS].questions = ["Is there more than one user?"]

    commit = persist(ws, state, Conversations(ws), SYSTEM, "requirements -> in review")

    assert commit is not None
    assert commit.files == [STATE_FILE]
    assert commit.reason == "requirements -> in review"
    assert load_state(Workspace.open(ws.root)) == state


def test_pending_messages_are_committed_with_the_next_state(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    conversations = Conversations(ws)
    conversations.append("design", "user", "Why is Task a dataclass?", author="Ada")
    conversations.append(
        "design", "assistant", "Because it only holds data.", author="design-agent"
    )

    commit = persist(ws, WorkflowState(), conversations, SYSTEM, "design discussion")

    assert commit is not None
    assert sorted(commit.files) == [".aise/conversations/design.jsonl", STATE_FILE]
    assert Conversations(Workspace.open(ws.root)).read("design") == [
        Message(role="user", content="Why is Task a dataclass?"),
        Message(role="assistant", content="Because it only holds data."),
    ]


def test_conversations_append_across_commits_in_order(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    conversations = Conversations(ws)
    conversations.append("orchestrator", "user", "first", author="Ada")
    persist(ws, WorkflowState(), conversations, SYSTEM, "one")
    conversations.append("orchestrator", "user", "second", author="Ada")

    assert [m.content for m in conversations.read("orchestrator")] == ["first", "second"]
    persist(ws, WorkflowState(), conversations, SYSTEM, "two")
    assert [m.content for m in Conversations(ws).read("orchestrator")] == ["first", "second"]


def test_nothing_changed_means_no_commit(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    persist(ws, WorkflowState(), Conversations(ws), SYSTEM, "init")

    assert persist(ws, WorkflowState(), Conversations(ws), SYSTEM, "again") is None


def test_corrupted_state_file_is_reported_not_reset(tmp_path: Path) -> None:
    ws = new_workspace(tmp_path)
    (ws.root / STATE_FILE).write_text('{"phases": {"requirements": {"status": "exploded"}}}')

    with pytest.raises(WorkflowError, match=r"workflow\.json"):
        load_state(ws)


def test_unknown_conversation_names_are_rejected(tmp_path: Path) -> None:
    conversations = Conversations(new_workspace(tmp_path))

    with pytest.raises(WorkflowError, match="conversation"):
        conversations.append("../../etc", "user", "x", author="Ada")
