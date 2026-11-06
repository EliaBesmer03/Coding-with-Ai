# Spec: testing (P5)

Status: **proposed** (2026-11-06)

Module id: `testing` · Depends on: `codegen` (and through it on `design`,
`python-adapter`, `workflow`, `artifact-store` and `agent-core`) · Package:
`src/aise/phases/testing/` · Inherits stack, commands, style, testing and boundaries from
[SPEC.md](SPEC.md).

## Assumptions and Source

This specification applies the existing approved capability boundary: P5 is one module,
`testing`; no new capability-map decomposition is required.

The following assumptions were checked against `../Project-Requirements-2026.pdf`, the
approved P1-P4 contracts and `../W5/lectures-testing-with-AI.pdf`:

1. Tests are derived first from approved requirements and design scenarios, then connected to
   the approved code. The code alone is never the test oracle.
2. P5 supports Python/pytest first, behind the existing `LanguageAdapter` boundary.
3. Generated code and generated tests execute only in the Docker sandbox. There is no host
   fallback and no network during a test run.
4. A failure may reveal a product defect, a test defect, a specification/design gap or an
   environment problem. P5 must distinguish these instead of changing code until a test passes.
5. Product-code fixes remain owned by P4. P5 supplies evidence and a focused fix request;
   developer approval remains necessary before any code change.
6. Coverage is evidence of execution, not proof of correctness. Strong, sourced oracles and a
   bounded mutation check complement line and branch coverage.
7. The existing web shell is extended enough to make the complete P5 flow reviewable and
   browser-testable. The final visual redesign remains a separate project-end activity.

## Objective

Generate a reviewable Python test suite from the **approved requirements, approved
`DesignModel` and approved P4 code contract**, run it safely, and explain the evidence to the
developer.

For every relevant acceptance condition and design scenario, the developer must be able to
see:

- what is tested and at which level;
- where the expected result (the oracle) came from;
- which requirement, use case, sequence and code element the test covers;
- each collected test's passed/failed/error/skipped outcome and whether the complete run timed out;
- line and branch coverage without presenting either as proof of correctness;
- why a failure occurred and which phase owns the proposed correction;
- the result of a selective re-run and the final complete regression run.

The developer remains in control. P5 may generate and revise test artefacts, but it never
silently weakens an assertion, changes product code, approves a phase or treats a failing run
as successful.

This module is the main evidence for:

- **P5 / C1:** tests visibly follow requirements and design rather than merely mirroring code;
- **C3:** results, failures, progress and recovery actions are understandable in the UI;
- **C4:** planner, writer, reviewer and diagnostician agents have separate typed contracts;
- **C5:** trace navigation reaches tests from requirements, UML and code and back;
- **C6:** all three showcase projects are executed in the same bounded pipeline;
- **C7:** generated tests detect a controlled injected defect and pass again after the defect is
  removed; real product defects additionally follow the developer-approved P4 fix flow.

## Scope

### In scope

- A typed `TestPlan` mapping acceptance conditions, use cases and sequence scenarios to unit,
  integration, system or manual acceptance checks.
- Explicit, source-backed oracles using arrange-act-assert: exact values, exceptions, state
  changes, interaction contracts or requirement-defined properties.
- Python test files and fixtures under `tests/`, generated with pytest and the standard
  library; external systems are replaced by deterministic local fakes at their approved
  boundaries.
- Deterministic plan, source, trace, oracle, quality and safety checks before execution.
- Test execution through `LanguageAdapter.run_tests()` in the existing Docker sandbox.
- Structured, persisted run evidence with outcomes, duration, coverage, findings and input
  fingerprints.
- Failure diagnosis and phase-owned fix recommendations.
- Hash-safe test-only revision proposals; selective failed-test re-runs followed by a complete
  regression run.
- A bounded, opt-in mutation probe for test-strength evidence and the required injected-defect
  demonstration.
- Test discussion, web presentation, trace navigation and browser evidence.

### Out of scope

- Changing requirements or UML in P5. Gaps are reported to P1/P2/P3.
- Writing or accepting product-code fixes in P5. P4 owns code revisions.
- Deployment verification and production smoke tests. P6 owns them.
- Arbitrary fuzzing, load testing, penetration testing or a general-purpose mutation framework.
- Browser automation against generated applications unless a later approved adapter capability
  provides it. P5 system tests use the project's supported Python/CLI/HTTP test interfaces.
- Languages other than Python.
- CI/CD configuration; it remains a later project decision.

## Tech Stack

The project-wide stack remains unchanged. Module-specific use:

| Concern | Choice |
|---|---|
| Agent roles | `AgentRunner` with typed Pydantic output; reasoning models plan, review and diagnose, coding models write or revise test files |
| Test framework | pytest inside the Python adapter's Docker test image |
| Test source of truth | `RequirementsDoc` + approved `DesignModel` + approved `CodePlan` and source |
| Execution | Existing `LanguageAdapter.run_tests`; read-only workspace, isolated writable report directory, no network |
| Coverage | pytest-cov line coverage plus additive branch details in `TestReport` |
| Traceability | Existing `@trace` syntax and `TraceIndex`, extended from requirement/design/code to tests |
| Mutation evidence | Small deterministic AST-based mutations applied only to a temporary staged copy |
| Persistence | Test sources, canonical plan and latest sanitized reports under `tests/`, committed atomically |
| Revision safety | Existing public P4 `FileEdit` shapes and hash checks, restricted by P5 to `tests/**` |

No new runtime dependency is approved by this spec. Generated tests use pytest, pytest-cov,
`unittest.mock` and dependencies already declared by the generated project. A request for an
additional test library is an explicit dependency decision and returns to P4 because P4 owns
`pyproject.toml`.

## Commands

```bash
# focused deterministic and scripted-agent tests
uv run pytest tests/phases/testing -q

# P5 workflow and web integration, without real models or Docker
uv run pytest tests/phases/testing tests/web/test_testing_story.py -q

# real sandbox execution; requires Docker Desktop
uv run pytest -m docker tests/phases/testing/test_sandbox_flow.py -q

# real-model showcase evaluation; ask first because it consumes API quota and Docker time
uv run pytest -m live tests/phases/testing/test_eval.py -q -s

# P5 implementation coverage
uv run pytest tests/phases/testing tests/web/test_testing_story.py \
  --cov=src/aise/phases/testing --cov-report=term-missing -q

# project-wide gates; showcases/ remains user-owned evaluation output
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src

# manual browser verification
uv run aise serve
```

## Inputs and Artefacts

### Required inputs

P5 reads only committed, approved project artefacts and current workflow state:

1. `requirements.md` through `Workspace.requirements()`;
2. `design/design.json` through `design.load_model()` plus the committed `design/*.mmd` views
   used by `TraceIndex`;
3. approved `src/**` and `pyproject.toml`;
4. the exact persisted `CodePlan` through `codegen.load_plan()`;
5. the P5 conversation for developer-provided testing instructions;
6. existing `tests/**` for revision, re-run or restart recovery, or for an explicit
   developer-approved adoption flow.

The initial workspace description is not passed to P5 agents. An expected result must be
supported by a requirement acceptance condition, a design decision/scenario or an explicit
developer answer. If no defensible oracle exists, P5 asks a question instead of inventing one.
Developer answers used as oracle sources are bound to the exact persisted workflow conversation
entry, including developer identity and timestamp, by SHA-256 and a short quoted excerpt.

An initial draft refuses to overwrite or silently absorb an existing test source or reserved P5
metadata file. If tests already exist without a valid P5 plan, P5 asks whether the developer
wants to adopt and map them or stop P5, then produces an adoption-or-stop proposal. P5 cannot
reach a valid full run while unplanned tests remain collectable. The adoption option contains the
exact unchanged files and scenario mapping. Adopted files record that developer-accepted proposal
option and are not edited without a later proposal.

### Produced artefacts

```text
<workspace>/tests/
├── unit/                       # isolated domain/value behaviour
├── integration/                # approved component and boundary interactions
├── system/                     # complete use-case paths through the application interface
├── conftest.py                 # shared deterministic fixtures, only when required
├── acceptance.md               # human checks not safely automatable
├── aise-plan.json              # canonical validated TestPlan
├── aise-report.json            # linked selected/full RunSequence
├── aise-mutation-report.json   # latest bounded mutation evidence, when requested
└── aise-defect-proof.json      # baseline → injected failure → restored pass evidence
```

Only files required by the plan are produced. Empty level directories are not created.
`aise-report.json` contains every selected and full run in the current re-run sequence, including
their order and parent links; it never reduces that sequence to an unverified Boolean. The file
is overwritten by the next accepted sequence and git history retains older evidence. Reports
bind themselves to SHA-256 fingerprints of requirements, design, code plan, source and test
files so a result cannot be presented as evidence for different inputs.

Candidate test files are first assembled in an isolated staging directory with the approved
workspace snapshot. Docker mounts that staging directory read-only. After static validation, P5
attempts execution and converts either a valid parsed report or a sanitized environment/report
failure into typed evidence. The candidate tests, finalized plan and evidence are then committed
to the real workspace in one atomic test-phase commit. A failed test run or infrastructure error
is preserved; unsafe raw/malformed report content is discarded and represented only by a bounded
`ExecutionError`.

## Architecture Decisions

| Topic | Decision |
|---|---|
| Derivation order | **Requirements/acceptance → use cases/sequences → test scenarios/oracles → code bindings.** Code is context for invocation, never the sole oracle. |
| Test pyramid | Many unit tests, fewer integration tests, and a small number of system tests. Human acceptance checks cover behaviour that cannot be automated honestly. |
| Oracle policy | Every scenario records typed artefact or developer-message provenance. Ambiguous expected behaviour blocks generation with a question. |
| Generation model | **Plan → deterministic plan checks → write by test file → source/reviewer checks → one test-only repair → sandbox run → diagnose → persist.** No unbounded loop. |
| Test isolation | External APIs, clocks, randomness and persistence boundaries use explicit deterministic fakes/fixtures. Product internals are not mocked merely to make assertions easy. |
| Execution | Generated tests and code execute only in Docker with no network, a read-only staged workspace, resource limits and host timeout. |
| Quality evidence | Trace completeness and strong oracles are mandatory. Line and branch coverage are complementary targets, not definitions of correctness. |
| Coverage targets | Clean showcase runs target at least 80% aggregate line coverage and 70% aggregate branch coverage, plus 100% functional-requirement and use-case trace coverage. Shortfalls remain visible findings. |
| Mutation evidence | Opt-in, at most five deterministic behaviour mutations per run. Mutants exist only in a temporary copy; equivalent/invalid mutants are reported separately and excluded from the score. |
| Failure handling | Deterministic evidence is classified before an LLM diagnosis. Failures are grouped by likely root cause; uncertainty is stated explicitly. |
| Fix ownership | Test defects may become P5 proposals. Product defects become a persisted typed `CodeFixRequest`, rendered deterministically into the existing P4 revision instruction only after the developer chooses **Send to code phase**. Requirement/design gaps route upstream. |
| Re-run | After a fix, run affected node IDs first for fast feedback, then the complete suite. Both records form one hash-linked `RunSequence`; a selective pass alone is never final evidence. |
| Skips and weakening | Generated `skip`, `xfail`, removed assertions, reduced thresholds and blanket exception handling are errors unless the developer explicitly approves a documented manual acceptance replacement. |
| Existing tests | Initial generation requires planned target files to be absent. Existing tests are preserved; adoption records their hashes and mapping, and later changes require a proposal. |
| Fingerprints | Exact-byte file-set fingerprints are path-bound; the typed code plan uses canonical JSON. Both SHA-256 algorithms are defined below, and P5 metadata reports are excluded from the test-content hash to avoid self-reference. |
| Safety limits | At most 64 generated test files and 300 scenarios, 256 KiB per generated source file and 4 MiB total generated test content; adapter reports retain their existing 5 MiB input cap. |
| Call budget | One plan call, one writer call per planned file, one reviewer call per file, at most one test-only repair per affected file, and one grouped diagnosis call per failed run. |
| Approval state | Error-free generation plus a completed full run enters `in_review`. An optional workflow `GuardsApproval` hook rechecks current fingerprints and the final full pass immediately before approval. Failed/error/timeout/unavailable execution remains visible in `needs_input`. |

## Threat Model

### Trust boundaries and assets

Untrusted inputs cross into P5 from LLM output, generated source/tests, developer instructions,
workspace files, dependency metadata, pytest output, JUnit XML and coverage JSON. Assets are the
host filesystem, credentials/environment, Docker daemon, network, developer source changes,
workflow truth and the integrity of displayed test evidence.

### Abuse cases and controls

| Abuse case | Control |
|---|---|
| A model emits `../`, absolute or symlink-escaping test paths | Pydantic shape checks plus the existing resolved workspace allowlist; P5 additionally restricts writes to `tests/**` |
| A generated test attempts host writes, network access, fork bombs or long sleeps | Read-only Docker mount, `--network none`, dropped capabilities, non-root user, memory/CPU/PID limits and timeout; no host fallback |
| A node ID injects pytest or shell options | Existing strict node-ID validation and argument-list subprocess calls only |
| Dependency text becomes a command or pulls an unapproved source | P4's validated PEP 508 contract; JSON exec-form install; P5 cannot edit dependencies |
| Malicious XML/JSON report content attacks the parser or escapes paths | Size caps, DOCTYPE/entity rejection, typed parsing, path normalization, truncation and refusal of outside-workspace paths |
| A prompt injection hidden in code/test output tells an agent to alter files or reveal secrets | Artefacts and reports are labelled untrusted context; tools enforce permissions; no secret values enter prompts; typed output is validated |
| A weak/generated test makes broken code look correct | Source-backed oracle, reviewer, trace checks, coverage gaps and bounded mutation evidence |
| A fix overwrites developer edits or changes the wrong phase | Expected hashes and current input fingerprints; test-only proposal paths; product changes routed to P4 |
| A stale report is shown or approved as current | Report fingerprints are compared before display/diagnosis/re-run; the workflow invokes P5's approval guard immediately before changing status |
| Huge output, too many tests or recursive agent repair causes denial of service/cost | File/count/size limits, report truncation, Docker limits and fixed model/repair budgets |

Security failures are errors, not warnings. The UI escapes all model, source and report text and
never renders traceback content as trusted HTML.

## Agent Workflow

### Roles

| Agent | Model role | Responsibility |
|---|---|---|
| `test-planner` | `reasoning` | Turn acceptance conditions, use cases and sequences into typed scenarios, levels, oracles, files and trace targets. Produces no test code. |
| `test-writer` | `coding` | Generate one planned pytest file at a time from the scenario and the minimum relevant public code surface. |
| `test-reviewer` | `reasoning` | Find weak/unsourced oracles, tests that only restate implementation, missing edge/failure paths, over-mocking and nondeterminism. Produces findings, not files. |
| `test-editor` | `coding` | Produce hash-guarded test-only edits for one repair pass or a developer-requested test revision. |
| `test-diagnostician` | `reasoning` | Explain sanitized failures, classify ownership and produce focused fix recommendations with evidence. |
| `test-discuss` | `reasoning` | Explain plans, oracles, traces, outcomes, coverage and mutation results without changing artefacts. |

### Initial draft

1. Confirm through workflow state that P4 is approved. Load requirements, design, code plan and
   source; rerun P4's deterministic code checks to reject stale or structurally invalid input.
2. Inventory `tests/**`. A valid persisted P5 plan resumes safely; otherwise any existing regular
   test/fixture content produces a proposal with exact file hashes and the complete proposed
   scenario mapping. Until the developer accepts one option, P5 performs no overwrite or run;
   unexplained reserved P5 metadata blocks recovery instead of being silently adopted.
3. Build an inventory of every acceptance condition, functional requirement, use case,
   sequence path, failure condition, external boundary and relevant NFR/constraint.
4. `test-planner` produces an internal plan draft. P5 assigns IDs, builds the approved
   `CodeModel`, computes `InputFingerprints` from exact files, and after writing/adoption fills
   the persisted `managed_files` hashes. `check_test_plan` receives those independently computed
   inputs, the exact managed-file bytes and provenance-preserving conversation entries, then
   verifies references, code qualnames, oracle sources, coverage, ownership, limits and
   deterministic ordering.
5. If a required oracle or observable interface is missing, return focused questions and save
   no speculative test suite.
6. Generate planned files in the order unit → integration → system. `test-writer` receives the
   relevant requirements/design slice, scenario, public code contract and only source needed to
   call the subject under test.
7. Parse candidate tests with the language adapter and run deterministic source, trace, quality
   and security checks. `test-reviewer` evaluates oracle strength and behavioural relevance.
8. Each file with an error receives at most one `test-editor` repair. Rebuild and recheck the
   complete candidate suite.
9. Assemble an isolated staged workspace and call `adapter.run_tests(...,
   branch_coverage=True)`. Parse all result data as untrusted.
10. Catch sandbox availability/build/run and report-parse failures and persist typed
    `ExecutionError` evidence with stage and recovery instructions; do not invent a `TestReport`.
11. If tests fail, deterministically classify obvious collection, timeout and environment cases,
   then ask `test-diagnostician` for grouped explanations and phase-owned recommendations.
12. Persist the candidate tests, canonical plan and one-record initial `RunSequence` atomically.
    Passing full runs enter review. Failing/error/timeout/unavailable attempts remain in
    `needs_input` with precise next actions and cannot be approved.

### Revision and fix flow

- A request to strengthen, add or correct a test produces a hash-safe P5 proposal. It includes
  the oracle source, trace impact, before/after files and predicted affected node IDs.
- Accept revalidates hashes and current requirement/design/code fingerprints, applies edits to
  a staged copy, runs affected tests, then the complete suite, and commits test artefacts plus
  the new report once. Discard changes nothing.
- A diagnosed product defect creates a persisted `CodeFixRequest`. P5 changes no source. Only
  the developer's **Send to code phase** action deterministically renders its references and
  evidence into the existing P4 `revise` instruction. The accepted P4 commit SHA is recorded by
  the subsequent P5 re-run.
- A requirement/design gap names the earliest blocking `REQ`/`UC`/diagram/decision reference.
  The developer resolves it upstream before regenerating tests.
- `revise(..., "Re-run failed tests")` first validates the prior report as **historical**
  evidence against its recorded source commit and testing-agent commit. Its plan/test hashes must
  still match current files; a source-hash change is allowed only when git history identifies the
  explicit accepted P4 fix commit. P5 then selects prior failed node IDs for fast feedback and
  follows a passing selection with the complete suite.
- The new sequence records `trigger="code_fix"`, the accepted source commit and the SHA-256 of
  the superseded report. Its selected/full attempts share the new input fingerprints and are
  persisted in order with run IDs and parent links.
- `trigger_commit_sha` identifies a pre-existing commit that introduced the effective input: the
  accepted P4 fix for `code_fix`, or the current approved input commit for `manual_rerun`. It is
  `None` for initial generation and `test_revision`, because their new test bytes and report are
  intentionally created in the same atomic commit; embedding that commit's own SHA would be a
  circular contract. The guard instead locates and authenticates the commit containing the report
  from git history. Every attempt against unchanged input appends to that sequence, up to 20
  records. A changed source/test input starts a new sequence and binds the previous report through
  `supersedes_report_sha256`; records are never silently dropped. Reaching 20 attempts stops
  automation. After explicit developer review, one `manual_rerun` rollover may start a new
  sequence with unchanged fingerprints, the current input commit and the prior report hash; this
  is the only unchanged-input rollover and retains the complete old sequence in git history.
- `revise(..., "Run all tests")` executes the complete current suite without regenerating it.
- `revise(..., "Analyze test strength")` runs the bounded mutation probe against a temporary
  copy. Its C7 proof persists a passing baseline, exact mutation diff/hashes, the failing mapped
  run and a passing full run after restoring the original bytes. No tracked source is changed.
- Immediately before P5 approval, `validate_approval` reloads the plan/report, recomputes all
  fingerprints and requires the sequence's final linked run to be a passing full run.

### Discussion

`discuss(ctx, message)` receives the approved artefacts, current test plan, reports, trace index
and only relevant test/source excerpts. It may explain why a scenario exists, how its oracle is
justified, what a failure means or why a mutant survived. It never returns edits, runs tests or
creates a commit.

## Typed Models and Public Interface

The following contracts are owned and re-exported by `aise.phases.testing`. P6/P7 may consume
them only through the public package.

```python
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from aise.adapters import TestReport
from aise.phases.codegen import FileEdit


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
GitSha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Rate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
TestLevel = Literal["unit", "integration", "system", "acceptance"]
OracleKind = Literal["exact", "exception", "state", "interaction", "property", "manual"]


class AcceptanceRef(BaseModel):
    requirement_id: ShortText          # REQ/NFR/CON id
    criterion: int = Field(ge=1)      # 1-based position in its acceptance list


class ArtifactOracleSource(BaseModel):
    kind: Literal["artifact"] = "artifact"
    ref: ShortText                     # REQ/NFR/CON, UC, sequence, decision
    acceptance: AcceptanceRef | None = None


class DeveloperOracleSource(BaseModel):
    kind: Literal["developer"] = "developer"
    entry_index: int = Field(ge=0)     # position in PhaseContext.conversation_entries
    entry_sha256: Sha256               # canonical ConversationEntry JSON defined below
    excerpt: ShortText                 # reviewable evidence, not a second source of truth


OracleSource = Annotated[
    ArtifactOracleSource | DeveloperOracleSource,
    Field(discriminator="kind"),
]


class Oracle(BaseModel):
    kind: OracleKind
    expected: LongText
    sources: list[OracleSource] = Field(min_length=1, max_length=16)


class CodeTarget(BaseModel):
    path: ShortText                    # workspace-relative approved src/** path
    element: ShortText                 # CodeModel qualname


class TestScenario(BaseModel):
    id: ShortText                     # TST-1, assigned deterministically by P5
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
    target_file: ShortText             # tests/unit/test_tasks.py, ...
    test_name: ShortText | None = None # None only for a manual acceptance scenario
    manual_reason: ShortText | None = None


class AdoptionApproval(BaseModel):
    proposal_id: ShortText
    option_index: int = Field(ge=0)
    option_sha256: Sha256               # canonical complete option payload


class ManagedTestFile(BaseModel):
    path: ShortText
    sha256: Sha256                     # current persisted bytes; refreshed after accepted edits
    origin: Literal["generated", "adopted"]
    adoption_approval: AdoptionApproval | None = None


class InputFingerprints(BaseModel):
    requirements_sha256: Sha256
    design_sha256: Sha256
    code_plan_sha256: Sha256
    source_sha256: Sha256


class TestPlan(BaseModel):
    package: ShortText
    inputs: InputFingerprints
    scenarios: list[TestScenario] = Field(min_length=1, max_length=300)
    managed_files: list[ManagedTestFile] = Field(min_length=1, max_length=64)
    line_coverage_target: Rate = 0.80
    branch_coverage_target: Rate = 0.70


class TestFinding(BaseModel):
    rule: ShortText
    severity: Literal["error", "warning"]
    message: LongText
    scenario_id: ShortText | None = None
    path: ShortText | None = None
    trace_ref: ShortText | None = None


class CodeFixRequest(BaseModel):
    diagnosis_ids: list[ShortText] = Field(min_length=1, max_length=64)
    source_sha256: Sha256
    instruction: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    trace_refs: list[ShortText] = Field(default_factory=list, max_length=64)


class FixRecommendation(BaseModel):
    owner: Literal["tests", "code", "requirements", "design", "environment", "unknown"]
    summary: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    action: LongText
    blocking_ref: ShortText | None = None
    code_request: CodeFixRequest | None = None


class FailureDiagnosis(BaseModel):
    id: ShortText
    nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    classification: Literal[
        "product_defect", "test_defect", "specification_gap",
        "environment", "flaky", "unknown"
    ]
    explanation: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=64)
    recommendation: FixRecommendation


class CompletedExecution(BaseModel):
    kind: Literal["completed"] = "completed"
    report: TestReport


class ExecutionError(BaseModel):
    kind: Literal["execution_error"] = "execution_error"
    stage: Literal["daemon", "image_build", "container_run", "report_parse"]
    error_type: ShortText
    message: ShortText
    recovery: ShortText


Execution = Annotated[
    CompletedExecution | ExecutionError,
    Field(discriminator="kind"),
]


class RunEvidence(BaseModel):
    id: ShortText                     # generated by trusted P5 code, never by the model
    kind: Literal["full", "selected"]
    previous_run_id: ShortText | None = None
    selected_nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    started_at: datetime
    finished_at: datetime
    plan_sha256: Sha256
    source_sha256: Sha256
    tests_sha256: Sha256
    source_commit_sha: GitSha | None    # None only for an uncommitted temporary mutation
    execution: Execution
    findings: list[TestFinding] = Field(default_factory=list, max_length=300)
    diagnoses: list[FailureDiagnosis] = Field(default_factory=list, max_length=300)


class RunSequence(BaseModel):
    id: ShortText
    trigger: Literal["initial", "test_revision", "code_fix", "manual_rerun"]
    trigger_commit_sha: GitSha | None
    supersedes_report_sha256: Sha256 | None = None
    runs: list[RunEvidence] = Field(min_length=1, max_length=20)
    final_full_run_id: ShortText | None = None


class MutationPatch(BaseModel):
    id: ShortText
    path: ShortText
    line: int = Field(ge=1)
    operator: Literal[
        "negate-condition", "replace-return", "arithmetic-boundary", "remove-call"
    ]
    original_sha256: Sha256
    mutated_sha256: Sha256
    original_source_sha256: Sha256     # aggregate source tree before mutation
    mutated_source_sha256: Sha256      # aggregate source tree after mutation
    unified_diff: LongText


class MutationResult(BaseModel):
    patch: MutationPatch
    outcome: Literal["killed", "survived", "equivalent", "invalid", "timeout", "error"]
    run: RunEvidence | None = None
    killing_tests: list[ShortText] = Field(default_factory=list, max_length=300)
    explanation: ShortText | None = None


class DefectProof(BaseModel):
    baseline: RunEvidence              # passing full run on approved source
    mutation: MutationPatch
    injected_failure: RunEvidence      # selected/full run on mutated temporary source
    restored: RunEvidence              # passing full run after exact-byte restoration


class MutationReport(BaseModel):
    plan_sha256: Sha256
    source_sha256: Sha256
    tests_sha256: Sha256
    results: list[MutationResult] = Field(min_length=1, max_length=5)
    defect_proof: DefectProof | None = None


class TestRevision(BaseModel):
    explanation: LongText
    oracle_impact: LongText
    trace_impact: LongText
    affected_nodeids: list[ShortText] = Field(default_factory=list, max_length=300)
    edits: list[FileEdit] = Field(min_length=1, max_length=64)


class TestProposalPayload(BaseModel):
    plan: TestPlan
    revision: TestRevision
    input_sha256: Sha256
    findings: list[TestFinding] = Field(default_factory=list, max_length=300)


class TestAgent(PhaseAgent):
    phase = Phase.TESTS
    async def draft(self, ctx: PhaseContext) -> PhaseOutcome: ...
    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome: ...
    async def discuss(self, ctx: PhaseContext, message: str) -> str: ...
    def preview(self, workspace: Workspace, proposal: Proposal,
                option: int) -> list[tuple[str, str, str]]: ...
    async def accept(self, ctx: PhaseContext, proposal: Proposal,
                     option: int) -> PhaseOutcome: ...
    def validate_approval(self, ctx: PhaseContext) -> None: ...


def check_test_plan(plan: TestPlan, requirements: RequirementsDoc,
                    design: DesignModel, code_plan: CodePlan,
                    code: CodeModel, expected: InputFingerprints,
                    conversation: Sequence[ConversationEntry],
                    developer: Author,
                    managed_files: Mapping[str, bytes]) -> list[TestFinding]: ...
def check_test_files(plan: TestPlan, files: Mapping[str, str],
                     trace: TraceIndex, code: CodeModel) -> list[TestFinding]: ...
def fingerprint(files: Mapping[str, bytes]) -> str: ...
def render_plan(plan: TestPlan) -> str: ...
def render_acceptance(plan: TestPlan) -> str: ...
def render_run(sequence: RunSequence) -> str: ...
def render_mutations(report: MutationReport) -> str: ...
def render_defect_proof(proof: DefectProof) -> str: ...
def load_test_plan(workspace: Workspace) -> TestPlan: ...
def load_run_sequence(workspace: Workspace) -> RunSequence: ...
```

The existing `aise.adapters.TestReport` contract is extended additively. Existing fields and
their semantics remain unchanged:

```python
class FileCoverage(BaseModel):
    line_rate: Rate
    branch_rate: Rate | None = None
    statements_covered: int = Field(ge=0)
    statements_total: int = Field(ge=0)
    branches_covered: int | None = Field(default=None, ge=0)
    branches_total: int | None = Field(default=None, ge=0)
    missing_lines: list[int] = []
    missing_branches: list[str] = []


class TestReport(BaseModel):
    # existing fields remain exactly as before
    status: Literal["passed", "failed", "error", "timeout"]
    tests: list[TestCase]
    coverage: dict[str, float]
    duration_s: float
    output_tail: str

    # optional additive detail; old serialized reports still validate
    coverage_details: dict[str, FileCoverage] = {}


class LanguageAdapter(Protocol):
    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport: ...
```

The bounded field types above are part of the contract. Model validators additionally reject
duplicate IDs/paths, inconsistent automated/manual fields, invalid run links/order, a
`final_full_run_id` that is not the last passing full run, product recommendations without a
`CodeFixRequest`, and unsupported mutation outcomes. A killed mutant requires a completed failing
run and at least one `killing_tests` entry; a survived mutant requires a completed passing run;
equivalent/invalid mutants require an explanation and do not enter the score. `DefectProof`
validation requires the baseline and restored source fingerprints to equal
`original_source_sha256`, the injected run to equal `mutated_source_sha256`, the mapped failing
test to appear in that run, and the restored run to be a completed passing full run. The exact
file diff must transform a file with `original_sha256` into `mutated_sha256`; recomputing the
whole staged trees must produce the two corresponding source fingerprints. New fields may be
added as optional defaults; existing public fields are not removed or retyped without a
documented cross-module migration.

Mutation-report validators additionally require unique patch IDs; every patch's
`original_source_sha256` to equal `MutationReport.source_sha256`; every result run's source hash
to equal its own patch's `mutated_source_sha256`; and every result/proof run's plan/test hashes to
equal `MutationReport.plan_sha256`/`tests_sha256`. The report's source hash, proof baseline and
proof restoration must all equal the proof patch's `original_source_sha256`; baseline and
restoration use the same non-null source commit. A `defect_proof` must reference exactly one
report result with the identical `MutationPatch`, `outcome="killed"`, the same injected run
ID/evidence and `killing_tests` equal to that run's failed mapped node IDs. Evidence from another
plan, suite, source tree or mutation therefore cannot be spliced into a valid report.

`FileCoverage` validators require covered counts not to exceed totals, require both branch counts
together or neither, and require each stored rate to equal its counts within `1e-9` (with `0/0`
defined as `0.0`). Aggregate rates are derived from summed counts and are never persisted as an
independent source of truth.

Every `RunEvidence` stored in a normal `RunSequence` requires a non-null source commit matching
its source fingerprint. Only `DefectProof.injected_failure` may use `source_commit_sha=None`,
because its mutated source exists solely in the isolated temporary tree; its exact tree hash is
instead bound by `MutationPatch.mutated_source_sha256`.

### Canonical fingerprints

All fingerprints use SHA-256; line endings are not normalised. A file-set hash is computed by
sorting validated workspace-relative POSIX paths by UTF-8 byte order and, for each file, hashing
`path UTF-8 + NUL + byte-length as 8-byte big-endian + exact file bytes`. Symlinks are refused
before hashing. Typed model fingerprints use the canonical JSON bytes stated below.

The sets are fixed:

- requirements: the singleton file set containing exact `requirements.md` bytes;
- design: exact bytes of `design/design.json` and every committed `design/*.mmd`, using the
  file-set algorithm above;
- code plan: UTF-8 of `json.dumps(plan.model_dump(mode="json"), sort_keys=True,
  separators=(",", ":"), ensure_ascii=False)`;
- adoption option: the same canonical JSON encoding of the complete `ProposalOption`, including
  title, explanation, impact text and payload;
- source: `pyproject.toml` plus every regular file under `src/**`;
- tests: every regular file under `tests/**` except `aise-plan.json`, `aise-report.json`,
  `aise-mutation-report.json` and `aise-defect-proof.json`;
- plan: canonical `render_plan(plan)` bytes.

A developer oracle records the zero-based index in `PhaseContext.conversation_entries` plus
SHA-256 of UTF-8 from `json.dumps(entry.model_dump(mode="json"), sort_keys=True,
separators=(",", ":"), ensure_ascii=False)`. The indexed entry must have `role="user"`, its
`author` must equal `ctx.developer.name`, and the stored excerpt must be contained verbatim in its
`content`. No Unicode or newline normalisation occurs; author, timestamp and index disambiguate
otherwise identical repeated messages. The workflow appends the current developer entry before
constructing the context and later persists those exact bytes, as specified in `SPEC-workflow.md`.

Paths are read through the workspace allowlist immediately before staging, persistence, report
display, proposal acceptance and phase approval. This prevents different implementations from
silently hashing different inputs and avoids report self-reference.

## Deterministic Checks

### Plan checks

`check_test_plan` reports errors for:

1. duplicate/malformed scenario IDs, test names or target paths;
2. paths outside `tests/**`, reserved report paths used as Python tests, or unsafe components;
3. unknown or missing requirement, acceptance-index, use-case, sequence, class, component,
   decision, code path or `CodeModel` qualname references;
4. any functional requirement, acceptance condition or use case without a scenario; automated
   scenarios are required unless the condition is genuinely non-automatable and a manual
   acceptance scenario records the reason;
5. a sequence success/failure path without an automated scenario or justified manual boundary;
6. an automated scenario without arrange, action, oracle, source reference, file or test name;
7. a manual oracle represented as an automated test, or an automated oracle represented only
   by prose;
8. unit tests that require unrelated components or system tests duplicated for every small rule;
9. an external boundary without a deterministic fake/fixture strategy;
10. coverage targets outside `0..1`, below the approved defaults, or changed without developer
    approval;
11. too many planned files/scenarios for configured safety limits;
12. duplicate managed paths; a scenario target or any regular file included in the canonical
    test-content fingerprint not present in `managed_files`; a managed file with the wrong current
    hash; an adopted file without a git-verifiable accepted proposal option that exactly contains
    its bytes and scenario mapping; or a generated file with an adoption approval;
13. a developer oracle entry hash absent from the exact P5 conversation, attributed to a
    non-developer author, or carrying an excerpt not contained in that exact entry;
14. a plan fingerprint that does not match the independently supplied approved inputs.

Before initial writing, every generated target path must be absent. Trusted P5 code finalizes the
persisted plan after generation by recording each generated file's current hash. After an
accepted test revision, the same atomic commit refreshes every changed managed-file hash. On
restart/re-run, hashes describe files that must exist now; they are not reused as pre-generation
`expected_absent` markers. Proposal `FileEdit` hashes provide the separate compare-and-swap guard.
For an adopted file, `adoption_approval` is mandatory and identifies the generic workflow
proposal option accepted through the developer-only `accept_proposal` action; it is forbidden for
a generated file. The canonical option payload contains every adopted path/hash and the complete
proposed scenario mapping. P5 recomputes `option_sha256`, verifies the proposal and acceptance in
git history, then persists the adopted hashes and first valid plan atomically. This approval does
not authorize later edits.

### Test source, trace and oracle checks

An error prevents execution or persistence:

- every Python test parses without importing or executing it on the host;
- every planned automated scenario exists exactly once as a pytest test definition;
- every discovered test definition maps to exactly one planned scenario; unplanned functions,
  classes, dynamic generation and extra parametrized definitions are errors;
- every test definition has `# @trace` tags reaching its scenario's requirements, use case and
  relevant design element;
- every functional requirement and use case reaches at least one test through
  `TraceIndex.realisations()`;
- no unknown/dangling trace references exist;
- no concrete test/fixture contains `pass`, ellipsis, `TODO`, `FIXME`, `NotImplementedError` or
  placeholder assertions;
- each test has a meaningful assertion or expected exception and follows arrange-act-assert;
- bare truthiness assertions, tautologies, unconditional success, assertion-free calls and
  snapshots copied from current output are errors;
- generated `skip`, `skipif` and `xfail` are errors unless mapped to an approved manual scenario;
- tests do not catch broad exceptions merely to pass;
- unit tests isolate external boundaries but do not mock the behaviour being tested;
- time, randomness and generated identifiers are controlled through public boundaries;
- test order and shared mutable global state may not determine outcomes;
- imports and calls target the approved package/API; test-only implementation hooks are refused;
- each planned `CodeTarget` resolves to the approved `CodeModel`, allowing exact code-to-test
  navigation independently of line-number changes;
- generated parametrization IDs use explicit ASCII slugs matching `[a-z0-9_-]+`, so every
  collected node ID passes the existing safe selective-run validator;
- no product source, `pyproject.toml`, deployment file or workspace metadata appears in a P5
  edit set.

### Run and report checks

- report files pass existing size, XML/JSON, path and text truncation limits;
- every reported node ID maps to exactly one planned test definition and no planned automated
  test disappears at collection time;
- a full run covers all collected tests; a selected run lists only validated requested IDs;
- `status="passed"` is inconsistent with failed/error outcomes and is rejected;
- skipped tests tied to functional behaviour are error findings;
- fingerprints match the exact staged inputs;
- aggregate line/branch rates are recomputed as the sum of covered counts divided by the sum of
  total counts across files (never by averaging per-file rates); trace coverage is likewise
  recomputed by P5 and never trusted from model text;
- current P5 full evidence must contain count-backed `coverage_details` for every approved source
  file and branch counts when branch coverage was requested; the optional default exists only so
  older adapter reports remain readable, never so a new run can omit evidence;
- run IDs are unique; each `previous_run_id` points to the immediately preceding record; all
  records in one sequence carry identical plan/source/test fingerprints;
- a selected pass is non-final; `final_full_run_id` must identify the last record and that record
  must be a completed, passing full run;
- every daemon, image-build, container-run or report-parse failure has a typed `ExecutionError`,
  no fabricated `TestReport`, and a bounded recovery message;
- a historical report may be used only to select prior failures after its own recorded commit and
  fingerprints are authenticated; it is visibly historical and cannot enter current diagnosis,
  mutation analysis, approval or UI success state;
- current evidence must match the working inputs exactly, including the accepted P4 source commit
  after a code fix.

### Reviewer scope

The reviewer does not repeat syntax or trace checks. It evaluates whether:

- expected values genuinely follow from approved artefacts instead of current implementation;
- happy paths, boundaries, invalid input and specified failure paths are represented;
- tests verify externally observable behaviour at the right level;
- mocks/fakes preserve approved component contracts;
- assertions are specific enough to catch silent logic errors;
- the suite is readable, deterministic, proportionate and likely to remain useful under
  refactoring;
- a high coverage number is masking weak or redundant tests.

## Coverage and Mutation Policy

Coverage is reported per source file and in aggregate. The default targets for clean showcase
evidence are 80% line and 70% branch coverage. The following rules prevent gaming:

- coverage never substitutes for requirement/use-case trace coverage;
- P5 never inserts `# pragma: no cover`, deletes tests, lowers thresholds or ignores files to
  make a metric green;
- generated boilerplate may be excluded only by a named developer-approved rule recorded in the
  report;
- threshold shortfalls name missing lines/branches and produce focused scenario suggestions;
- 100% coverage is never described as proof that the program is bug-free.

The mutation probe is deliberately bounded and opt-in:

1. establish and persist a passing full baseline on the exact approved source/tests;
2. select at most five behaviour-bearing source locations connected to traced scenarios;
3. record the exact original/mutated SHA-256 values and unified diff, then create one mutation at
   a time in a temporary copy;
4. run the smallest mapped tests and persist their complete sanitized evidence;
5. restore the original bytes, verify their hash, and run/persist a complete passing suite for
   the C7 demonstration;
6. classify each mutant as killed, survived, equivalent, invalid, timeout or error; a kill must
   name the failing mapped tests, while equivalent/invalid classifications require an explanation;
7. never modify or commit product source;
8. exclude invalid/equivalent mutants from the score with an explanation;
9. report surviving mutants as test-strength gaps, not automatically as product bugs.

The mutation score is `killed / (killed + survived)` when that denominator is non-zero. Timeout,
error, invalid and equivalent results remain visible but never improve or reduce that score.

For the C7 demonstration and each clean live-eval case, `aise-defect-proof.json` must contain the
linked passing baseline, injected diff, failing run and passing post-restoration full run for at
least one valid mutation. This is stronger evidence than a bare `outcome="killed"` or coverage
number without pretending to prove total correctness.

## Code Style

P5 implementation follows the project-wide strict Python rules. Generated tests use explicit
names, one behavioural reason per test, deterministic fixtures and direct trace metadata.

```python
from todo.service import TaskService


# @trace -> REQ-2, UC-2, sequence:complete-task
def test_complete_task_marks_the_selected_task_done(service: TaskService) -> None:
    # Arrange
    task = service.add("Buy milk")

    # Act
    completed = service.complete(task.id)

    # Assert - REQ-2 defines the observable state change.
    assert completed.done is True
    assert service.get(task.id).done is True
```

Conventions:

- files: `tests/<level>/test_<subject>.py`;
- tests: `test_<action>_<observable_result>`;
- fixtures describe domain roles, not generic `data`/`obj`;
- comments explain oracle provenance or non-obvious setup, not syntax;
- parametrization is used for meaningful boundaries, not to inflate test count;
- every generated parametrization has an explicit safe ASCII ID (`lowercase`, digits, `_`, `-`)
  so failed cases are selectively re-runnable;
- assertion messages add domain context when pytest's expression output is insufficient.

## Changes to Other Modules

### `python-adapter`

- Add optional branch-coverage collection and additive `coverage_details` while preserving the
  existing `coverage: dict[str, float]` line-rate contract.
- Implement the provider-owned `TestExecutionError` contract proposed in
  `SPEC-python-adapter.md`; `run_tests` assigns daemon, image-build, container-run and report-parse
  stages at the operation site, and P5 converts that typed error into persisted `ExecutionError`.
- Preserve all current isolation, dependency-image caching, node-ID validation and report
  hardening behaviour.
- No mutation API is added to the adapter; P5 stages one mutated workspace and calls the normal
  test runner.

### `artifact-store`

- No path-classification change: all P5 source, plan and report artefacts live under `tests/**`
  and remain `ArtifactKind.TEST`.
- Existing Python trace extraction covers test definitions; JSON/Markdown evidence has no
  executable trace tags.

### `workflow`

- Keep `PhaseAgent` and phase order unchanged. Implement the provider-owned optional
  `GuardsApproval` contract proposed in `SPEC-workflow.md`; its synchronous
  `validate_approval(ctx)` is called by `Workflow.approve()` immediately before status changes.
  Existing phase agents need no change.
- Existing `revise` handles explicit re-run and mutation-analysis instructions; existing
  proposal acceptance handles test-only revisions.
- P5 uses `questions`/`needs_input` for failed, unavailable or ambiguous states. Only an
  error-free full execution returns `in_review`; the approval guard additionally prevents a
  developer edit made after that run from blessing stale evidence.

The guard also verifies from git history that the current plan/report came from the testing
agent's atomic run commit and that no later developer commit touched the plan, report or any
managed/adopted test file. A later testing-agent evidence commit is allowed only when it leaves
the bound source/test fingerprints unchanged. A normal refusal raises `GateError`, leaves state
and artefacts byte-identical and is surfaced through the workflow's existing readable conflict
response; unexpected exceptions use normal phase-failure handling.

### `codegen`

- P5 consumes only public `CodePlan`, `FileEdit`, loaders and deterministic checks.
- Product-defect diagnoses persist a typed `CodeFixRequest`. After an explicit developer action,
  P5 deterministically renders it into the existing free-text P4 revision boundary and records
  the resulting accepted P4 commit on re-run. P5 never applies source edits or rewrites
  `pyproject.toml`.

### `web-shell`

- Replace the tests stand-in with `TestAgent`.
- The Tests tab shows plan coverage, latest full/selected status, counts, duration, line/branch
  coverage, requirement/use-case trace coverage, findings, grouped diagnoses and source links.
- Add explicit **Run all**, **Re-run failed** and **Analyze test strength** actions. They route
  through the existing workflow lock and SSE progress stream.
- Reuse generic proposal previews for test revisions and preserve escaped plain-text rendering.
- Add browser-checklist evidence for generated tests, a failing injected defect, diagnosis,
  controlled restoration/approved fix handoff, linked selective re-run and final full pass.

### `requirements` and `design`

- No model change. P5 consumes the approved acceptance conditions, use cases, sequences,
  decisions and trace IDs. Missing oracle information is reported upstream rather than added to
  these artefacts by P5.

## Acceptance Criteria

1. Starting P5 is possible only after P4 approval. Prompts contain approved requirements,
   design and the minimum relevant code contract/source; the initial description is absent.
2. A valid `TestPlan` round-trips through Pydantic and deterministic rendering. Invalid paths,
   IDs, references, fingerprints, targets, levels and oracles each have focused failing tests.
3. Every functional requirement, acceptance condition and use case has at least one scenario.
   Executable scenarios are required unless a genuinely non-automatable condition has a reviewed
   manual acceptance scenario with rationale; sequence success/failure paths follow the same rule.
4. Missing or contradictory oracle information produces focused questions and no speculative
   expected value.
5. Generated unit, integration and system tests use pytest, meaningful assertions, deterministic
   fixtures and external-boundary fakes; placeholders, weak assertions, silent skips and unsafe
   edits are rejected.
6. Every automated test has valid trace tags and exactly one planned scenario. Validated
   `CodeTarget`s make navigation reach tests from requirements, use cases, sequence/design
   elements and exact code qualnames, with no dangling or unplanned tests.
7. Initial generation uses the bounded plan/write/review/repair budget, runs from an isolated
   staged snapshot and atomically commits test files, canonical plan and sanitized report.
8. Docker execution is read-only, networkless and resource-limited. Generated code/tests cannot
   alter the workspace, reach the network or leave a running container after timeout.
9. A full report contains per-test outcome/message/location/duration, whole-run timeout state,
   output tail, per-file and aggregate line/branch coverage, trace coverage, canonical input
   fingerprints and findings. Malformed or oversized result files are refused.
10. A clean run enters `in_review`. Failed, collection-error, timeout, daemon, image-build,
    container-run and report-parse attempts remain typed and visible in `needs_input`, preserve
    honest evidence and give actionable recovery without fabricating a `TestReport`.
11. Diagnoses group related failures, cite sanitized evidence, state uncertainty and classify
    ownership as tests, code, requirements, design, environment or unknown.
12. A test defect can produce a hash-safe test-only proposal with before/after, oracle impact and
    trace impact. Accept rechecks and commits once; discard changes nothing; stale hashes or input
    fingerprints preserve current files and fail clearly.
13. A product defect creates no P5 source edit. It persists a focused typed `CodeFixRequest`; only
    the developer can send its deterministically rendered evidence to P4. Requirement/design gaps
    similarly name the earliest upstream blocker.
14. After an approved fix, P5 re-runs validated failed node IDs first and then the complete suite.
    One `RunSequence` proves order, common inputs and the final passing full run; a selected pass
    alone never becomes final success evidence.
15. Coverage reports identify missing lines/branches without weakening tests or thresholds. Clean
    showcase evidence reaches at least 80% line, 70% branch and 100% functional/use-case trace
    coverage, or records the exact honest limitation.
16. The bounded mutation probe never changes tracked source, reports every mutation outcome and
    persists an auditable passing baseline → exact injected diff → failing generated test →
    exact-byte restoration → passing full-run proof.
17. `discuss` explains scenarios, oracle provenance, traces, outcomes, diagnoses, coverage and
    mutations without changing files, running code or creating commits.
18. Through the web app: approve code → start tests → inspect plan/files/traces → view a run →
    understand a failure → hand a product fix to P4 or accept a test proposal → re-run selected
    and full suite → approve tests.
19. Security: malicious paths, node IDs, dependencies, test code, JUnit/coverage data, model text
    and HTML cannot escape the workspace/sandbox, execute on the host or render as trusted UI.
20. Immediately before approval, P5's workflow guard recomputes canonical fingerprints and
    refuses missing, stale, unavailable or non-passing final full-run evidence.
21. Default tests cover `src/aise/phases/testing/` at least 90%; project-wide pytest, scoped Ruff
    checks/format and strict mypy are green without suppressions or weakened checks.
22. Live evaluation on `todo-cli`, `library-web` and `group-chat` reuses stored approved P2/P4
    inputs, executes generated tests in Docker and records files, scenarios, oracle/trace coverage,
    linked run outcomes, line/branch coverage, defect proof, mutation evidence, findings, calls,
    tokens and duration. Reports are written before assertions so partial or failed evidence
    remains honest.

## Project Structure

```text
src/aise/phases/testing/
├── __init__.py       # public TestAgent/models/check/load functions
├── models.py         # plans, scenarios, oracles, findings, evidence and diagnoses
├── planning.py       # inventory, plan validation, ordering and prompt slices
├── checks.py         # source, trace, oracle, quality and report checks
├── render.py         # canonical plan, acceptance and report JSON/Markdown
├── staging.py        # isolated snapshot assembly and input fingerprints
├── mutations.py      # bounded deterministic temporary mutations
└── agent.py          # planner/writer/reviewer/editor/diagnostician orchestration
src/aise/prompts/testing/
├── plan.md
├── write.md
├── review.md
├── edit.md
├── diagnose.md
└── discuss.md
tests/phases/testing/
├── conftest.py
├── test_models.py
├── test_planning.py
├── test_checks.py
├── test_render.py
├── test_staging.py
├── test_mutations.py
├── test_agent_draft.py
├── test_agent_failures.py
├── test_agent_revise.py
├── test_approval_guard.py
├── test_integration.py
├── test_sandbox_flow.py
└── test_eval.py
tests/web/test_testing_story.py
```

## Testing Strategy

### Pure tests

- Pydantic validation, stable serialization and backwards-compatible report parsing.
- One positive and one focused negative fixture per plan, source, trace, oracle, report and
  security rule.
- Canonical fingerprint stability/change tests cover requirement bytes, `design.json`, each
  committed Mermaid view, code-plan JSON, source paths/bytes and managed test bytes; symlinks and
  path-order ambiguity are refused.
- Developer-oracle tests cover the current pending entry, repeated content, indices, exact
  canonical JSON, developer author, timestamp, role and excerpt.
- Managed-file lifecycle tests cover initial generation, restart, accepted revision and explicit
  developer-approved adoption without permitting a later silent edit.
- Deterministic mutation operators tested against tiny source fixtures; tracked source must be
  byte-identical before and after every case. Tampered file hashes, source-tree hashes, diffs,
  plan/test fingerprints, killing tests, cross-mutant splicing and restoration evidence are each
  rejected.
- Coverage aggregation uses summed counts and includes zero-statement files, missing branch data,
  inconsistent rates and malformed values.

### Agent tests

- `ScriptedLLM` controls planner, writer, reviewer, editor and diagnostician outputs.
- Exact call-budget assertions and one-repair maximum.
- Prompt assertions prove approved upstream artefacts and oracle sources are included while the
  initial description, unrelated internals, secrets and full raw output are absent.
- Failure grouping and fix ownership are tested for product, test, specification, environment,
  flaky and unknown cases.

### Integration and web tests

- Real `Workspace`, git, workflow, `PythonAdapter`, P4 artefacts and trace index in `tmp_path`.
- Candidate staging → fake adapter report → atomic save; no Docker in the default suite.
- Test proposal preview/accept/discard/conflict; product-fix handoff; selected/full re-run rules.
- Run-sequence tests cover initial/test-revision commit-cycle avoidance, the 20-attempt stop and
  the single developer-authorized unchanged-input rollover.
- Historical-report authentication followed by an accepted P4 source commit; the old report may
  select failures but cannot be treated as current evidence.
- Typed daemon, image-build, container-run and report-parse errors survive restart and remain
  non-approvable without a fabricated report.
- Approval-guard refusal after requirement/design/code/test edits made after the last full run.
- HTTP/SSE presentation, escaped failure text, stale report badges, trace links and action gates.

### Docker tests

- Real generated fixture project: pass, assertion failure, collection error, timeout, no network,
  read-only workspace and selected/full reruns.
- Inject one deterministic defect; prove the generated test fails, then prove the restored/fixed
  source passes.
- Tests use marker `docker` and are excluded from the default suite when no daemon is available.

### Live evaluation

- Reuse exact stored, human-reviewed P2 designs and P4 source fixtures; do not regenerate
  upstream phases during P5 evaluation.
- Run each case independently through `AISE_EVAL_CASES` for quota/error recovery.
- Write each report before quality assertions and retain failed attempts.
- Generated tests execute only in Docker; external integrations use approved local fakes.
- Compare the small, medium and larger cases, including honest limits and mutation survivors.

## Boundaries

### Always

- Derive scenarios and expected results from approved requirements/design before inspecting code
  behaviour as evidence.
- Validate all model output, paths, hashes, reports and node IDs at their boundaries.
- Keep deterministic checks separate from LLM review and diagnosis.
- Execute generated code/tests only in the hardened Docker sandbox.
- Preserve failed/error/timeout evidence and show it to the developer.
- Run selected tests only as feedback and a complete suite as final evidence.
- Keep fixes phase-owned and require developer acceptance for every artefact change.
- Treat coverage, mutation score and LLM diagnosis as fallible evidence, not proof.

### Ask first

- Adding a dependency or changing generated-project `pyproject.toml`.
- Changing `TestReport`, `TestPlan`, proposal payload or workspace artefact contracts beyond the
  additive fields approved here.
- Enabling network, writable source mounts, higher sandbox limits or longer default timeout.
- Raising model call/repair budgets or mutation count.
- Lowering coverage/trace targets, adding exclusions or allowing generated skip/xfail markers.
- Running the full three-showcase live evaluation against paid APIs.

### Never

- Use current code output as the sole expected value or ask an LLM whether its own answer is
  correct without an external property/oracle.
- Run or import generated code/tests on the host.
- Let an LLM choose shell arguments, paths, dependencies, commits or phase approvals directly.
- Modify product code, requirements, design, deployment or workflow metadata from P5.
- Make a failing test pass by deleting it, weakening/removing its assertion, adding a silent
  skip/xfail, swallowing exceptions or lowering a quality threshold.
- Persist a stale, malformed or mismatched report as current evidence.
- Send secrets, environment values, unrelated project files or unbounded tracebacks to a model.

## Success Criteria

- All 22 acceptance criteria are covered by deterministic, scripted-agent, integration, web,
  Docker and live-evaluation evidence.
- The complete P5 browser story is understandable to a developer who has not read the source.
- Each showcase has generated, traced tests and an honest persisted run report; at least one
  injected behaviour defect is detected by each clean showcase suite.
- P5 implementation coverage is at least 90%, and project-wide pytest, Ruff and strict mypy are
  green without suppressions, deleted tests or weakened thresholds.
- A human reviews the generated tests, oracle provenance, failure explanations and final re-run
  before P5 is marked done in `CAPABILITY-MAP.md`.

## Open Questions

None. The choices above are part of the proposed P5 contract and require human approval before
planning begins.
