"""Strict public contracts for the P5 testing phase.

These models accept LLM output and persisted evidence, so unknown fields, unsafe paths,
unbounded text and internally inconsistent links are rejected at the boundary.
"""

import difflib
import hashlib
from collections.abc import Mapping
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from aise.adapters import TestReport
from aise.phases.codegen import FileEdit

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
GitSha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Rate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
TestLevel = Literal["unit", "integration", "system", "acceptance"]
OracleKind = Literal["exact", "exception", "state", "interaction", "property", "manual"]
SourceText = Annotated[str, StringConstraints(max_length=256 * 1024)]
DiffText = Annotated[
    str, StringConstraints(min_length=1, max_length=16_384, strip_whitespace=False)
]


class ContractModel(BaseModel):
    __test__: ClassVar[bool] = False
    model_config = ConfigDict(extra="forbid", validate_default=True)


class AcceptanceRef(ContractModel):
    requirement_id: ShortText
    criterion: int = Field(ge=1)


class ArtifactOracleSource(ContractModel):
    kind: Literal["artifact"] = "artifact"
    ref: ShortText
    acceptance: AcceptanceRef | None = None


class DeveloperOracleSource(ContractModel):
    kind: Literal["developer"] = "developer"
    entry_index: int = Field(ge=0)
    entry_sha256: Sha256
    excerpt: ShortText


OracleSource = Annotated[ArtifactOracleSource | DeveloperOracleSource, Field(discriminator="kind")]


class Oracle(ContractModel):
    kind: OracleKind
    expected: LongText
    sources: list[OracleSource] = Field(min_length=1, max_length=16)


class CodeTarget(ContractModel):
    path: ShortText
    element: ShortText

    @field_validator("path")
    @classmethod
    def _source_path(cls, value: str) -> str:
        return _path(value, root="src")


class TestScenario(ContractModel):
    id: ShortText
    title: ShortText
    level: TestLevel
    automated: bool
    requirements: list[ShortText] = Field(default_factory=list, max_length=64)
    acceptance: list[AcceptanceRef] = Field(default_factory=list, max_length=64)
    use_cases: list[ShortText] = Field(default_factory=list, max_length=64)
    design_refs: list[ShortText] = Field(default_factory=list, max_length=64)
    code_targets: list[CodeTarget] = Field(default_factory=list, max_length=64)
    arrange: list[ShortText] = Field(default_factory=list, max_length=32)
    action: LongText
    oracle: Oracle
    target_file: ShortText
    test_name: ShortText | None = None
    manual_reason: ShortText | None = None

    @field_validator("target_file")
    @classmethod
    def _target_file(cls, value: str) -> str:
        return _path(value, root="tests")

    @field_validator("requirements", "use_cases", "design_refs")
    @classmethod
    def _unique_refs(cls, values: list[str], info: object) -> list[str]:
        return _unique(values, str(getattr(info, "field_name", "references")))

    @model_validator(mode="after")
    def _automation_fields(self) -> "TestScenario":
        if self.automated:
            if self.test_name is None:
                raise ValueError("automated scenarios require test_name")
            if self.manual_reason is not None:
                raise ValueError("automated scenarios cannot have a manual_reason")
            if self.oracle.kind == "manual":
                raise ValueError("automated scenarios cannot use a manual oracle")
        else:
            if self.level != "acceptance":
                raise ValueError("manual scenarios must use the acceptance level")
            if self.test_name is not None:
                raise ValueError("manual scenarios cannot have a test_name")
            if self.manual_reason is None:
                raise ValueError("manual scenarios require manual_reason")
            if self.oracle.kind != "manual":
                raise ValueError("manual scenarios require a manual oracle")
        return self


class AdoptionApproval(ContractModel):
    proposal_id: ShortText
    option_index: int = Field(ge=0)
    option_sha256: Sha256


class ManagedTestFile(ContractModel):
    path: ShortText
    sha256: Sha256
    origin: Literal["generated", "adopted"]
    adoption_approval: AdoptionApproval | None = None

    @field_validator("path")
    @classmethod
    def _test_path(cls, value: str) -> str:
        return _path(value, root="tests")

    @model_validator(mode="after")
    def _adoption_provenance(self) -> "ManagedTestFile":
        if self.origin == "adopted" and self.adoption_approval is None:
            raise ValueError("adopted files require adoption_approval")
        if self.origin == "generated" and self.adoption_approval is not None:
            raise ValueError("generated files cannot have adoption_approval")
        return self


class InputFingerprints(ContractModel):
    requirements_sha256: Sha256
    design_sha256: Sha256
    code_plan_sha256: Sha256
    source_sha256: Sha256


class TestPlan(ContractModel):
    package: ShortText
    inputs: InputFingerprints
    scenarios: list[TestScenario] = Field(min_length=1, max_length=300)
    managed_files: list[ManagedTestFile] = Field(min_length=1, max_length=64)
    line_coverage_target: Rate = 0.80
    branch_coverage_target: Rate = 0.70

    @model_validator(mode="after")
    def _unique_ids_and_paths(self) -> "TestPlan":
        _unique([scenario.id for scenario in self.scenarios], "scenario ids")
        _unique([item.path for item in self.managed_files], "managed file paths")
        return self


class TestFinding(ContractModel):
    rule: ShortText
    severity: Literal["error", "warning"]
    message: LongText
    scenario_id: ShortText | None = None
    path: ShortText | None = None
    trace_ref: ShortText | None = None

    @field_validator("path")
    @classmethod
    def _optional_path(cls, value: str | None) -> str | None:
        return _path(value) if value is not None else None


class CodeFixRequest(ContractModel):
    diagnosis_ids: list[ShortText] = Field(min_length=1, max_length=64)
    source_sha256: Sha256
    instruction: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    trace_refs: list[ShortText] = Field(default_factory=list, max_length=64)


class FixRecommendation(ContractModel):
    owner: Literal["tests", "code", "requirements", "design", "environment", "unknown"]
    summary: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    action: LongText
    blocking_ref: ShortText | None = None
    code_request: CodeFixRequest | None = None

    @model_validator(mode="after")
    def _code_request_matches_owner(self) -> "FixRecommendation":
        if self.owner == "code" and self.code_request is None:
            raise ValueError("code recommendations require code_request")
        if self.owner != "code" and self.code_request is not None:
            raise ValueError("only code recommendations may include code_request")
        return self


class FailureDiagnosis(ContractModel):
    id: ShortText
    nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    classification: Literal[
        "product_defect", "test_defect", "specification_gap", "environment", "flaky", "unknown"
    ]
    explanation: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    recommendation: FixRecommendation


class CompletedExecution(ContractModel):
    kind: Literal["completed"] = "completed"
    report: TestReport


class ExecutionError(ContractModel):
    kind: Literal["execution_error"] = "execution_error"
    stage: Literal["daemon", "image_build", "container_run", "report_parse"]
    error_type: ShortText
    message: ShortText
    recovery: ShortText


Execution = Annotated[CompletedExecution | ExecutionError, Field(discriminator="kind")]


class RunEvidence(ContractModel):
    id: ShortText
    kind: Literal["full", "selected"]
    previous_run_id: ShortText | None = None
    selected_nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    started_at: datetime
    finished_at: datetime
    plan_sha256: Sha256
    source_sha256: Sha256
    tests_sha256: Sha256
    source_commit_sha: GitSha | None
    execution: Execution
    findings: list[TestFinding] = Field(default_factory=list, max_length=300)
    diagnoses: list[FailureDiagnosis] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _run_shape(self) -> "RunEvidence":
        if self.finished_at < self.started_at:
            raise ValueError("finished_at cannot be earlier than started_at")
        if self.kind == "full" and self.selected_nodeids:
            raise ValueError("full runs cannot have selected_nodeids")
        if self.kind == "selected" and not self.selected_nodeids:
            raise ValueError("selected runs require selected_nodeids")
        _unique(self.selected_nodeids, "selected_nodeids")
        return self


class RunSequence(ContractModel):
    id: ShortText
    trigger: Literal["initial", "test_revision", "code_fix", "manual_rerun"]
    trigger_commit_sha: GitSha | None
    supersedes_report_sha256: Sha256 | None = None
    runs: list[RunEvidence] = Field(min_length=1, max_length=20)
    final_full_run_id: ShortText | None = None

    @model_validator(mode="after")
    def _linked_runs(self) -> "RunSequence":
        _unique([run.id for run in self.runs], "run ids")
        fingerprints = {(run.plan_sha256, run.source_sha256, run.tests_sha256) for run in self.runs}
        if len(fingerprints) != 1:
            raise ValueError("all runs must use identical input fingerprints")
        for index, run in enumerate(self.runs):
            expected_previous = self.runs[index - 1].id if index else None
            if run.previous_run_id != expected_previous:
                raise ValueError("previous_run_id must point to the immediately preceding run")
            if run.source_commit_sha is None:
                raise ValueError("normal run evidence requires a source commit")
            if index and run.started_at < self.runs[index - 1].finished_at:
                raise ValueError("runs must be stored in execution order")
        if self.final_full_run_id is not None:
            final = self.runs[-1]
            if self.final_full_run_id != final.id or not _is_passing_full(final):
                raise ValueError("final_full_run_id must identify the last passing full run")
        return self


class MutationPatch(ContractModel):
    id: ShortText
    path: ShortText
    line: int = Field(ge=1)
    operator: Literal["negate-condition", "replace-return", "arithmetic-boundary", "remove-call"]
    original_sha256: Sha256
    mutated_sha256: Sha256
    original_source_sha256: Sha256
    mutated_source_sha256: Sha256
    unified_diff: DiffText
    # Optional exact bytes make the patch independently reconstructable. Older evidence that
    # only contains hashes/diffs remains loadable, but new probes always persist these fields.
    original_content: SourceText | None = None
    mutated_content: SourceText | None = None

    @field_validator("path")
    @classmethod
    def _source_path(cls, value: str) -> str:
        return _path(value, root="src")

    @model_validator(mode="after")
    def _hashes_change(self) -> "MutationPatch":
        if self.original_sha256 == self.mutated_sha256:
            raise ValueError("mutation must change the file hash")
        if self.original_source_sha256 == self.mutated_source_sha256:
            raise ValueError("mutation must change the source fingerprint")
        if (self.original_content is None) != (self.mutated_content is None):
            raise ValueError(
                "mutation original_content and mutated_content must be provided together"
            )
        if self.original_content is not None and self.mutated_content is not None:
            original_hash = _sha256(self.original_content)
            mutated_hash = _sha256(self.mutated_content)
            if original_hash != self.original_sha256:
                raise ValueError("mutation original_content does not match original_sha256")
            if mutated_hash != self.mutated_sha256:
                raise ValueError("mutation mutated_content does not match mutated_sha256")
            expected = "".join(
                difflib.unified_diff(
                    self.original_content.splitlines(keepends=True),
                    self.mutated_content.splitlines(keepends=True),
                    fromfile=self.path,
                    tofile=self.path,
                )
            )
            if self.unified_diff != expected:
                raise ValueError("mutation unified_diff does not exactly transform the file")
        return self


class MutationResult(ContractModel):
    patch: MutationPatch
    outcome: Literal["killed", "survived", "equivalent", "invalid", "timeout", "error"]
    run: RunEvidence | None = None
    killing_tests: list[ShortText] = Field(default_factory=list, max_length=300)
    explanation: ShortText | None = None

    @model_validator(mode="after")
    def _evidence_matches_outcome(self) -> "MutationResult":
        _unique(self.killing_tests, "killing_tests")
        if self.outcome == "killed":
            report = _completed_report(self.run)
            if report is None or report.status != "failed" or not self.killing_tests:
                raise ValueError("killed mutations require a failed run and killing_tests")
            failed = {case.nodeid for case in report.failed()}
            if not set(self.killing_tests) <= failed:
                raise ValueError("killing_tests must name failed tests from the run")
        elif self.outcome == "survived":
            report = _completed_report(self.run)
            if report is None or report.status != "passed" or self.killing_tests:
                raise ValueError("survived mutations require a passing run and no killing_tests")
        elif self.outcome in ("equivalent", "invalid"):
            if self.explanation is None:
                raise ValueError(f"{self.outcome} mutations require an explanation")
            if self.killing_tests:
                raise ValueError(f"{self.outcome} mutations cannot have killing_tests")
        elif self.outcome == "timeout":
            report = _completed_report(self.run)
            if report is None or report.status != "timeout":
                raise ValueError("timeout mutations require a timed-out run")
        elif self.outcome == "error":
            if self.run is None or not isinstance(self.run.execution, ExecutionError):
                raise ValueError("error mutations require typed execution-error evidence")
        return self


class DefectProof(ContractModel):
    baseline: RunEvidence
    mutation: MutationPatch
    injected_failure: RunEvidence
    restored: RunEvidence

    @model_validator(mode="after")
    def _linked_proof(self) -> "DefectProof":
        if not _is_passing_full(self.baseline) or not _is_passing_full(self.restored):
            raise ValueError("baseline and restored evidence must be passing full runs")
        injected_report = _completed_report(self.injected_failure)
        if injected_report is None or injected_report.status != "failed":
            raise ValueError("injected evidence must be a completed failing run")
        if self.baseline.source_sha256 != self.mutation.original_source_sha256:
            raise ValueError("baseline source does not match the original mutation source")
        if self.restored.source_sha256 != self.mutation.original_source_sha256:
            raise ValueError("restored source does not match the original mutation source")
        if self.injected_failure.source_sha256 != self.mutation.mutated_source_sha256:
            raise ValueError("injected source does not match the mutated source")
        if self.injected_failure.source_commit_sha is not None:
            raise ValueError("temporary injected evidence cannot claim a source commit")
        if (
            self.baseline.source_commit_sha is None
            or self.baseline.source_commit_sha != self.restored.source_commit_sha
        ):
            raise ValueError("baseline and restoration require the same source commit")
        hashes = {
            (run.plan_sha256, run.tests_sha256)
            for run in (self.baseline, self.injected_failure, self.restored)
        }
        if len(hashes) != 1:
            raise ValueError("defect-proof runs must use identical plan and test fingerprints")
        return self


class MutationReport(ContractModel):
    plan_sha256: Sha256
    source_sha256: Sha256
    tests_sha256: Sha256
    results: list[MutationResult] = Field(min_length=1, max_length=5)
    defect_proof: DefectProof | None = None
    source_files: dict[ShortText, SourceText] | None = None

    @model_validator(mode="after")
    def _linked_results(self) -> "MutationReport":
        _unique([result.patch.id for result in self.results], "mutation patch ids")
        if self.source_files is not None:
            source_bytes: dict[str, bytes] = {}
            total = 0
            for path, content in self.source_files.items():
                if path != "pyproject.toml":
                    _path(path, root="src")
                total += len(content.encode("utf-8"))
                source_bytes[path] = content.encode("utf-8")
            if total > 4 * 1024 * 1024:
                raise ValueError("mutation source_files exceed 4 MiB")
            if _fingerprint(source_bytes) != self.source_sha256:
                raise ValueError("mutation source_files do not match source_sha256")
        for result in self.results:
            if result.patch.original_source_sha256 != self.source_sha256:
                raise ValueError("mutation original source must match the report source")
            if self.source_files is not None:
                _check_patch_tree(result.patch, self.source_files, self.source_sha256)
            if result.run is not None:
                if result.run.source_sha256 != result.patch.mutated_source_sha256:
                    raise ValueError("mutation run must use the mutated source fingerprint")
                if (
                    result.run.plan_sha256 != self.plan_sha256
                    or result.run.tests_sha256 != self.tests_sha256
                ):
                    raise ValueError("mutation run fingerprints must match the report")
        if self.defect_proof is not None:
            proof = self.defect_proof
            if (
                proof.baseline.plan_sha256 != self.plan_sha256
                or proof.baseline.tests_sha256 != self.tests_sha256
                or proof.baseline.source_sha256 != self.source_sha256
            ):
                raise ValueError("defect proof fingerprints must match the mutation report")
            matching = [
                result
                for result in self.results
                if result.outcome == "killed"
                and result.patch == proof.mutation
                and result.run == proof.injected_failure
            ]
            injected_report = _completed_report(proof.injected_failure)
            assert injected_report is not None  # guaranteed by DefectProof validation
            failed = [case.nodeid for case in injected_report.failed()]
            if len(matching) != 1 or matching[0].killing_tests != failed:
                raise ValueError("defect proof must match exactly one killed mutation result")
        return self


def _check_patch_tree(
    patch: MutationPatch,
    source_files: Mapping[str, str],
    source_sha256: str,
) -> None:
    original = source_files.get(patch.path)
    if original is None:
        raise ValueError("mutation patch path is missing from source_files")
    if _sha256(original) != patch.original_sha256:
        raise ValueError("mutation patch does not match the reported source file")
    if patch.mutated_content is None:
        raise ValueError("tree-backed mutation evidence requires exact mutated content")
    if _fingerprint({path: content.encode() for path, content in source_files.items()}) != (
        source_sha256
    ):
        raise ValueError("mutation source tree changed")
    mutated_tree = {
        path: (patch.mutated_content if path == patch.path else content).encode()
        for path, content in source_files.items()
    }
    if _fingerprint(mutated_tree) != patch.mutated_source_sha256:
        raise ValueError("mutation mutated_content does not produce mutated_source_sha256")


class TestRevision(ContractModel):
    explanation: LongText
    oracle_impact: LongText
    trace_impact: LongText
    affected_nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    edits: list[FileEdit] = Field(min_length=1, max_length=64)
    # New scenarios for added tests. Their `id` is a placeholder: trusted P5 code assigns the
    # next stable TST identifiers before the plan is checked, proposed or committed.
    added_scenarios: list[TestScenario] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def _test_only_edits(self) -> "TestRevision":
        _unique(self.affected_nodeids, "affected_nodeids")
        paths = [edit.path for edit in self.edits]
        _unique(paths, "edit paths")
        for path in paths:
            _path(path, root="tests")
        return self


class TestProposalPayload(ContractModel):
    plan: TestPlan
    revision: TestRevision
    input_sha256: Sha256
    findings: list[TestFinding] = Field(default_factory=list, max_length=300)


def _path(value: str, root: str | None = None) -> str:
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise ValueError("path must be a plain workspace-relative POSIX path")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("path must be a plain workspace-relative POSIX path")
    path = PurePosixPath(value)
    if any(part.casefold() == ".git" for part in path.parts):
        raise ValueError("path must not point into a git directory")
    if root is not None and (not path.parts or path.parts[0] != root):
        raise ValueError(f"path must stay under {root}/")
    return path.as_posix()


def _unique(values: list[str], label: str) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must not contain duplicates")
    return values


def _completed_report(run: RunEvidence | None) -> TestReport | None:
    if run is None or not isinstance(run.execution, CompletedExecution):
        return None
    return run.execution.report


def _is_passing_full(run: RunEvidence) -> bool:
    report = _completed_report(run)
    return run.kind == "full" and report is not None and report.status == "passed"


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _fingerprint(files: Mapping[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path, content in sorted(files.items(), key=lambda item: item[0].encode("utf-8")):
        digest.update(_path(path).encode())
        digest.update(b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()
