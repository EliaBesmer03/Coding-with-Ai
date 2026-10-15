"""Structured outputs of the requirements agents and the findings of the review."""

from typing import Literal

from pydantic import BaseModel

from aise.store.requirements import Priority, RequirementType


class Question(BaseModel):
    text: str
    why: str = ""  # what cannot be decided without the answer
    options: list[str] = []  # typical answers, to make answering quick


class Analysis(BaseModel):
    blocking: list[Question] = []
    notes: str = ""


class RequirementDraft(BaseModel):
    """A requirement as the writer proposes it; the code assigns the final ID."""

    existing_id: str | None = None  # set when revising an existing requirement
    title: str
    type: RequirementType
    priority: Priority
    source: str | None = None  # verbatim quote from the description or the answers
    description: str = ""
    acceptance: list[str] = []


class Draft(BaseModel):
    requirements: list[RequirementDraft]
    open_questions: list[str] = []


class Finding(BaseModel):
    rule: str  # check rule id, or "critic"
    requirement_id: str | None = None
    message: str
    severity: Literal["error", "warning"] = "warning"


class Review(BaseModel):
    findings: list[Finding] = []
