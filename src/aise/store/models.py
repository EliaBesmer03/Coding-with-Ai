from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class ArtifactKind(StrEnum):
    REQUIREMENTS = "requirements"
    DIAGRAM = "diagram"
    CODE = "code"
    TEST = "test"
    DEPLOYMENT = "deployment"
    DOC = "doc"


class Author(BaseModel):
    kind: Literal["agent", "developer"]
    name: str
    email: str | None = None  # agents get a synthetic address; only developers keep theirs

    @property
    def git_email(self) -> str:
        return self.email or f"{self.name.lower().replace(' ', '-')}@aise.local"


class FileChange(BaseModel):
    path: str  # workspace-relative, POSIX
    content: str | None  # None = delete


class Commit(BaseModel):
    sha: str
    author: Author
    reason: str
    at: datetime
    files: list[str]


class ProjectInfo(BaseModel):
    name: str
    slug: str
    description: str
    created: datetime
    language: str = "python"


class Adoption(BaseModel):
    """Result of adopting hand edits: the commit (if any) and files that were not adopted."""

    commit: Commit | None
    ignored: list[str]
