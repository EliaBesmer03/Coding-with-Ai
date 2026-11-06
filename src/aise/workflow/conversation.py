"""Per-phase chat logs in `.aise/conversations/<name>.jsonl`; committed with the state."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from aise.core import Message
from aise.store import FileChange, Workspace
from aise.workflow.errors import WorkflowError
from aise.workflow.phases import Phase

NAMES = {*(phase.value for phase in Phase), "orchestrator"}


class ConversationEntry(BaseModel):
    """One persisted conversation entry with its exact provenance."""

    role: Literal["user", "assistant"]
    content: str
    author: str
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Conversations:
    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self._pending: dict[str, list[ConversationEntry]] = {}

    def append(
        self, name: str, role: Literal["user", "assistant"], content: str, author: str
    ) -> None:
        self._check(name)
        entry = ConversationEntry(role=role, content=content, author=author)
        self._pending.setdefault(name, []).append(entry)

    def entries(self, name: str) -> list[ConversationEntry]:
        """Committed and pending entries with exact provenance, oldest first."""
        self._check(name)
        entries = [*self._committed(name), *self._pending.get(name, [])]
        return [entry.model_copy(deep=True) for entry in entries]

    def read(self, name: str) -> list[Message]:
        """Committed and pending messages of one conversation, oldest first."""
        return [Message(role=entry.role, content=entry.content) for entry in self.entries(name)]

    def pending_changes(self) -> list[FileChange]:
        changes = []
        for name, entries in sorted(self._pending.items()):
            lines = [e.model_dump_json() for e in [*self._committed(name), *entries]]
            changes.append(FileChange(path=_path(name), content="\n".join(lines) + "\n"))
        return changes

    def clear_pending(self) -> None:
        self._pending.clear()

    def _committed(self, name: str) -> list[ConversationEntry]:
        path = self._workspace.root / _path(name)
        if not path.exists():
            return []
        return [
            ConversationEntry.model_validate_json(line)
            for line in path.read_text().splitlines()
            if line
        ]

    @staticmethod
    def _check(name: str) -> None:
        if name not in NAMES:
            raise WorkflowError(f"unknown conversation {name!r}; expected one of {sorted(NAMES)}")


def _path(name: str) -> str:
    return f".aise/conversations/{name}.jsonl"
