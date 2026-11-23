"""P7 public contracts: drift between code, design, traces and deployment; change records."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DriftLayer = Literal["design_code", "code_design", "trace", "deployment"]
Repair = Literal["design_follows_code", "code_follows_design", "regenerate_deployment", "reverify"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DriftItem(ContractModel):
    """One disagreement. `design_code`: the design says X, the code does not; `code_design`: the
    code has X, the design does not."""

    layer: DriftLayer
    rule: str
    subject: str  # class:X, class:X.op, a file path or a node
    message: str
    path: str | None = None
    repair: list[Repair] = Field(min_length=1)
    accepted: bool = False  # already present when the code phase was approved

    def key(self) -> tuple[str, str, str]:
        return (self.layer, self.rule, self.subject)


class CodeDrift(ContractModel):
    in_sync: bool
    items: list[DriftItem] = Field(default_factory=list)  # new since the code approval
    accepted: list[DriftItem] = Field(default_factory=list)  # present at approval, informational
    baseline_sha: str | None = None

    @model_validator(mode="after")
    def _in_sync_means_no_items(self) -> "CodeDrift":
        if self.in_sync == bool(self.items):
            raise ValueError("in_sync must be true exactly when there are no new drift items")
        return self


ChangeKind = Literal["requirement", "design", "code", "bug"]
Category = Literal["corrective", "preventive", "adaptive", "additive", "perfective", "emergency"]
VersionImpact = Literal["patch", "minor", "major"]
ChangeStatus = Literal["open", "needs_input", "done", "abandoned"]
StepPhase = Literal["requirements", "design", "code", "tests", "deployment"]


class Reproduction(ContractModel):
    """A bug report pinned down: the exact input, what should happen, what happens."""

    steps: str
    expected: str
    observed: str


class ChangeStep(ContractModel):
    phase: StepPhase
    action: str  # what P7 asked the phase agent to do
    outcome: str  # the phase agent's summary
    commit: str | None = None
    at: datetime


class Change(ContractModel):
    id: str  # CHG-1
    text: str  # the developer's request, verbatim
    kind: ChangeKind
    category: Category
    version_impact: VersionImpact
    rationale: str
    earliest_phase: StepPhase
    instructions: dict[StepPhase, str]
    reproduction: Reproduction | None = None
    status: ChangeStatus = "open"
    questions: list[str] = Field(default_factory=list)
    start_sha: str
    end_sha: str | None = None
    created: datetime
    steps: list[ChangeStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _bug_has_reproduction(self) -> "Change":
        if self.kind == "bug" and self.reproduction is None and self.status != "needs_input":
            raise ValueError("a bug change needs a reproduction")
        return self


class PhaseReport(ContractModel):
    phase: StepPhase
    files: list[str] = Field(default_factory=list)
    trace_ids: list[str] = Field(default_factory=list)
    commits: list[str] = Field(default_factory=list)
    status: str  # current workflow status of the phase


class ChangeReport(ContractModel):
    change: Change
    phases: list[PhaseReport]
    drift_after: CodeDrift | None = None
