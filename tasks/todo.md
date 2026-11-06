# Tasks: testing (P5)

Plan: [plan.md](plan.md) · Specification: [SPEC-testing.md](../SPEC-testing.md)

Every task also clears the standing Definition of Done: its acceptance criteria are met; new
behaviour has red/green tests; focused and existing tests pass; runtime/error paths are verified;
Ruff formatting/checks and strict mypy pass for changed code; public contracts and security
implications are documented; no suppressions, skipped tests or weakened gates are introduced;
and unrelated user-owned content—especially `showcases/`—is untouched.

Default agent tests use `ScriptedLLM`. Real Docker tests use `-m docker`; real-model evaluation
uses `-m live`. Neither marked suite is silently substituted with host execution or fake success.

---

## Task 1: Preserve exact developer-conversation provenance

**Description:** Extend the workflow provider contract so the current developer entry is created
before `PhaseContext`, exposed as an exact `ConversationEntry` with author/time provenance, and
persisted unchanged after success or failure. The existing model-facing `Message` projection
remains the prior history because the current request is already passed separately. Existing
phase agents must continue to work without modification.

**Acceptance criteria:**

- [x] Revision, answer and discussion calls expose the current developer entry before the agent runs
- [x] Canonical entries preserve role, content, author and timestamp through restart/persistence
- [x] Existing agents receive the same `ctx.conversation` projection and all prior workflow tests remain compatible

**Verification:**

- `uv run pytest tests/workflow/test_workflow.py tests/workflow/test_state.py -q`
- `uv run ruff check src/aise/workflow tests/workflow`
- `uv run mypy src`

**Evidence (2026-11-06):** focused workflow tests `24 passed`; full suite `911 passed,
17 deselected`; Ruff check/format and strict mypy passed.

**Dependencies:** None

**Files likely touched:** `src/aise/workflow/conversation.py`, `src/aise/workflow/workflow.py`,
`src/aise/workflow/__init__.py`, `tests/workflow/test_workflow.py` · **Estimated scope:** M

---

## Task 2: Add deterministic phase-approval guards

**Description:** Add the optional runtime-checkable `GuardsApproval` protocol and invoke it with a
fresh context immediately before approval mutates state. A normal `GateError` must preserve every
byte and status; unexpected exceptions follow the existing failure path. The orchestrator gains no
approval capability.

**Acceptance criteria:**

- [x] Agents without the protocol approve exactly as before; a returning guard permits approval
- [x] `GateError` refusal changes no state, metadata, artefact or commit and remains a readable conflict
- [x] Unexpected guard failures use existing failure handling and no approval tool reaches the orchestrator

**Verification:**

- `uv run pytest tests/workflow/test_workflow.py tests/workflow/test_orchestrator.py -q -k 'approve or guard'`
- `uv run ruff check src/aise/workflow tests/workflow`
- `uv run mypy src`

**Evidence (2026-11-06):** focused approval/orchestrator tests `8 passed`; full suite
`914 passed, 17 deselected`; Ruff check/format and strict mypy passed.

**Dependencies:** Task 1

**Files likely touched:** `src/aise/workflow/workflow.py`, `src/aise/workflow/__init__.py`,
`tests/workflow/test_workflow.py`, `tests/workflow/test_orchestrator.py` · **Estimated scope:** M

---

## Task 3: Expose typed test execution and branch coverage

**Description:** Extend the adapter additively with `TestExecutionError`, count-backed per-file
coverage, and `branch_coverage=True`. Classify daemon, image-build, container-run and report-parse
errors at their operation sites without parsing messages. Preserve legacy line-rate fields and
timeout-as-report behaviour.

**Acceptance criteria:**

- [x] Each infrastructure/report failure produces the exact typed stage with bounded safe text
- [x] Line/branch covered and total counts parse safely while old reports still validate
- [x] Existing isolation, dependency caching, node-ID validation and timeout semantics do not regress

**Verification:**

- `uv run pytest tests/adapters/test_report_parsing.py tests/adapters/test_run_tests.py -q`
- `uv run ruff check src/aise/adapters tests/adapters`
- `uv run mypy src`

**Evidence (2026-11-06):** focused adapter tests `49 passed, 3 deselected`; full suite
`922 passed, 17 deselected`; Ruff check/format and strict mypy passed.

**Dependencies:** None

**Files likely touched:** `src/aise/adapters/base.py`, `src/aise/adapters/python/testing.py`,
`src/aise/adapters/python/__init__.py`, `tests/adapters/test_report_parsing.py`,
`tests/adapters/test_run_tests.py` · **Estimated scope:** M

---

## Checkpoint A: provider trust boundaries

- [x] Tasks 1-3 acceptance criteria are green
- [x] `uv run pytest tests/workflow tests/adapters -q` (`205 passed, 9 deselected`)
- [x] `uv run ruff check src tests` and `uv run ruff format --check src tests`
- [x] `uv run mypy src`
- [ ] Human reviews additive workflow/adapter fields and failure semantics

---

## Task 4: Publish bounded testing models

**Description:** Create the public Pydantic contracts for plans, scenarios, typed oracle sources,
managed/adopted files, findings, diagnoses, executions, run sequences, revisions, mutations and
defect proof. Apply all size/count/path/hash/discriminator invariants and export the stable P5 API.

**Acceptance criteria:**

- [x] Valid examples round-trip without data loss and mutable defaults are isolated
- [x] Invalid bounds, discriminators, links, manual/automated combinations and mutation outcomes fail focally
- [x] Consumers import public contracts only through `aise.phases.testing`

**Verification:**

- `uv run pytest tests/phases/testing/test_models.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence (2026-11-06):** focused model tests `19 passed`; full suite `941 passed,
17 deselected`; Ruff check/format and strict mypy passed.

**Dependencies:** Tasks 1 and 3

**Files likely touched:** `src/aise/phases/testing/__init__.py`,
`src/aise/phases/testing/models.py`, `tests/phases/testing/__init__.py`,
`tests/phases/testing/test_models.py` · **Estimated scope:** M

---

## Task 5: Render, load and fingerprint testing artefacts

**Description:** Implement stable JSON/Markdown rendering and loading for plan, acceptance,
run-sequence, mutation and defect-proof artefacts. Build exact path-bound file-set fingerprints,
canonical model/conversation/proposal hashes and isolated staging snapshots with symlink refusal.

**Acceptance criteria:**

- [x] Re-rendering identical models is byte-identical and every loader rejects malformed/oversized artefacts
- [x] Every approved input class changes only its defined fingerprint when bytes/path membership change
- [x] Staging includes the approved snapshot, excludes self-referential reports and never follows symlinks

**Verification:**

- `uv run pytest tests/phases/testing/test_render.py tests/phases/testing/test_staging.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** 13 focused tests and the full suite (`954 passed, 17 deselected`) pass;
Ruff check/format and strict mypy pass for the complete source and test trees.

**Dependencies:** Task 4

**Files likely touched:** `src/aise/phases/testing/render.py`,
`src/aise/phases/testing/staging.py`, `tests/phases/testing/test_render.py`,
`tests/phases/testing/test_staging.py` · **Estimated scope:** M

---

## Task 6: Validate plans, oracles and adopted tests

**Description:** Implement deterministic inventory and `check_test_plan`. Cover all requirement,
acceptance, use-case, sequence/design and `CodeModel` references; typed developer-oracle
provenance; manual boundaries; managed-file hashes; and proposal-only adoption of existing tests.

**Acceptance criteria:**

- [x] Functional requirements, acceptance conditions and use cases have valid executable or justified manual coverage
- [x] Every oracle/reference/code target resolves against independently supplied approved inputs and exact developer entries
- [x] Existing tests remain untouched until a developer-accepted proposal binds exact bytes and scenario mapping

**Verification:**

- `uv run pytest tests/phases/testing/test_planning.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** 16 focused planning tests, the 48-test Checkpoint B suite and the full suite
(`970 passed, 17 deselected`) pass. A deliberate hash-check mutation fails the ownership tests;
Ruff check/format and strict mypy pass for the complete source and test trees.

**Dependencies:** Tasks 1, 4 and 5

**Files likely touched:** `src/aise/phases/testing/planning.py`,
`tests/phases/testing/conftest.py`, `tests/phases/testing/test_planning.py` · **Estimated scope:** M

---

## Checkpoint B: canonical trustworthy plans

- [x] Tasks 4-6 acceptance criteria are green
- [x] `uv run pytest tests/phases/testing/test_models.py tests/phases/testing/test_render.py tests/phases/testing/test_staging.py tests/phases/testing/test_planning.py -q`
- [x] Canonical hashes have positive/change/tamper tests for every input class
- [x] Ruff checks/format and strict mypy are green
- [ ] Human reviews public model and persisted artefact contracts

---

## Task 7: Enforce source, trace, oracle and security checks

**Description:** Implement static checks for generated/adopted pytest source without importing it
on the host. Prove exact scenario/test mapping, safe parameter IDs, trace completeness, meaningful
assertions, controlled nondeterminism, boundary fakes, path ownership and anti-weakening rules.

**Acceptance criteria:**

- [x] Every discovered test maps exactly once to a planned scenario and all required traces/code targets resolve
- [x] Placeholders, tautologies, unsourced snapshots, silent skips, broad catches and unsafe edits are errors
- [x] Clean unit/integration/system fixtures pass without importing or executing generated tests on the host

**Verification:**

- `uv run pytest tests/phases/testing/test_checks.py tests/store/test_trace_code.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** 33 focused source-check tests and the combined 42-test trace/check suite pass;
the full suite passes (`1003 passed, 17 deselected`). A deliberate weak-assertion mutation fails
the focused tests; Ruff check/format and strict mypy pass for the complete source and test trees.

**Dependencies:** Tasks 4 and 6

**Files likely touched:** `src/aise/phases/testing/checks.py`,
`tests/phases/testing/test_checks.py`, `tests/store/test_trace_code.py` · **Estimated scope:** M

---

## Task 8: Plan and write an in-memory test suite

**Description:** Implement the first vertical `TestAgent.draft` slice. Load approved P4 inputs,
build the inventory and trusted IDs/fingerprints, call one planner, then one writer per planned
file in unit→integration→system order. Give each writer only the relevant artefact/code slice and
produce no workspace write yet.

**Acceptance criteria:**

- [x] Planner prompts contain approved requirements/design/code contracts but not the initial workspace description
- [x] Writer calls follow deterministic file order and receive only mapped scenarios/source surfaces
- [x] Missing oracle/interface or invalid plan returns focused questions/findings and leaves HEAD unchanged

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_draft.py -q -k 'plan or writer'`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** All 6 focused agent tests and the 50-test agent/check/trace integration block pass;
the full suite passes (`1010 passed, 17 deselected`). A deliberate writer-order mutation fails
the focused test; Ruff check/format and strict mypy pass for the complete source and test trees.

**Dependencies:** Tasks 5-7

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/prompts/testing/plan.md`, `src/aise/prompts/testing/write.md`,
`tests/phases/testing/test_agent_draft.py` · **Estimated scope:** M

---

## Task 9: Review and repair the candidate suite

**Description:** Add deterministic whole-suite checks, one reviewer per file and at most one
test-only repair for each failing file. Rebuild and recheck globally, then either stop cleanly or
return the fully validated in-memory candidate to the execution slice. This task still performs no
workspace write.

**Acceptance criteria:**

- [x] Reviewers return findings only and each erroneous file receives at most one editor call
- [x] Remaining static/security errors preserve HEAD and workspace files; clean candidates proceed to execution
- [x] The final candidate has refreshed managed-file hashes and passes complete plan/source checks without persistence

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_draft.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** All 10 focused draft/review tests and the 43-test Checkpoint C generation suite
pass; the full suite passes (`1014 passed, 17 deselected`). Exact planner/writer/reviewer/editor
budgets, stale editor hashes, remaining static errors and unchanged HEAD are covered. A deliberate
hash-guard mutation fails its focused test; project-wide Ruff check/format and strict mypy pass.

**Dependencies:** Task 8

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/prompts/testing/review.md`, `src/aise/prompts/testing/edit.md`,
`tests/phases/testing/test_agent_draft.py` · **Estimated scope:** M

---

## Checkpoint C: generated suite

- [x] Tasks 7-9 acceptance criteria are green
- [x] Exact planner/writer/reviewer/editor call budgets are asserted
- [x] `uv run pytest tests/phases/testing/test_checks.py tests/phases/testing/test_agent_draft.py -q`
- [x] Ruff checks/format and strict mypy are green
- [ ] Human reviews prompt boundaries, generated fixture quality and no-write candidate semantics

---

## Task 10: Execute staged tests and persist linked run evidence

**Description:** Connect `TestAgent` to the typed adapter using the isolated staged tree. Convert
completed reports and all typed execution failures into bounded `RunEvidence`/`RunSequence`,
preserve every attempt and enforce selected/full parent links, fingerprint equality and rollover.
Persist the validated candidate tests, finalized plan and sanitized evidence in one atomic commit.

**Acceptance criteria:**

- [x] Pass/fail/timeout and four execution-error stages persist atomically with exact candidate bytes and survive restart
- [x] Run IDs, parent links, fingerprints, commit provenance and 20-attempt rollover validate deterministically
- [x] Selected passes remain non-final; only the last completed passing full run may be final evidence

**Verification:**

- `uv run pytest tests/phases/testing/test_sandbox_flow.py tests/phases/testing/test_agent_failures.py -q -k 'run or execution or sequence'`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** The 10 focused sandbox/execution tests pass for completed `passed`, `failed`,
`error` and `timeout` reports plus all four typed adapter-failure stages. They prove read-only
staging cleanup, mandatory branch coverage, exact candidate persistence, canonical fingerprints,
single-commit evidence, sequence links and the 20-attempt bound. The full suite passes
(`1024 passed, 17 deselected`); a deliberate branch-coverage mutation fails its focused test;
project-wide Ruff check/format and strict mypy pass.

**Dependencies:** Tasks 3, 5 and 9

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/phases/testing/staging.py`, `src/aise/phases/testing/render.py`,
`tests/phases/testing/test_sandbox_flow.py`,
`tests/phases/testing/test_agent_failures.py` · **Estimated scope:** M

---

## Task 11: Validate coverage, reports and current evidence

**Description:** Complete report checks and deterministic aggregation. Validate node IDs,
collection completeness, result consistency, per-file counts/rates, aggregate line/branch rates,
trace coverage and current-vs-historical fingerprints. Keep backward-readable reports from being
accepted as current P5 evidence when count-backed details are missing.

**Acceptance criteria:**

- [x] Aggregate rates use summed counts, handle zero totals and reject inconsistent/malformed details
- [x] Full/selected reports match planned collected tests and sanitized size/path/text boundaries
- [x] Historical reports may select prior failures but cannot enter current diagnosis, mutation or approval success

**Verification:**

- `uv run pytest tests/phases/testing/test_checks.py tests/phases/testing/test_render.py -q -k 'report or coverage or stale'`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** All 12 focused report/coverage/staleness tests and the 57-test integrated
report/sandbox/failure suite pass. Counts are summed rather than averaged; zero totals, missing
branch data, legacy-only reports, invalid collection/status data, unsafe paths, oversized text,
non-finite rates and stale plan/source/test/commit fingerprints fail closed. A reported pass with
invalid evidence persists honestly but cannot become final success. The full suite passes
(`1033 passed, 17 deselected`); a deliberate fingerprint-gate mutation fails both current and
stale evidence tests; project-wide Ruff check/format and strict mypy pass.

**Dependencies:** Tasks 3, 7 and 10

**Files likely touched:** `src/aise/phases/testing/checks.py`,
`src/aise/phases/testing/render.py`, `tests/phases/testing/test_checks.py`,
`tests/phases/testing/test_render.py` · **Estimated scope:** M

---

## Task 12: Diagnose failures and assign phase ownership

**Description:** Add deterministic failure grouping followed by one bounded diagnostician call.
Produce evidence-citing explanations, uncertainty and typed recommendations for tests, code,
requirements, design, environment or unknown ownership without changing any artefact.

**Acceptance criteria:**

- [x] Collection, timeout, environment and related test failures are grouped before model diagnosis
- [x] Every diagnosis cites sanitized evidence, states uncertainty and has exactly one valid owner/action
- [x] Product defects include a typed `CodeFixRequest`; test/spec/environment cases cannot masquerade as one

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_failures.py -q`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Evidence:** Deterministic grouping handles execution errors, collection failures, timeouts,
report-integrity failures and related test failures before one bounded diagnostician call. Model
output is checked against exact redacted evidence, mapped trace references and the allowed
classification-to-owner matrix; trusted code alone creates diagnosis IDs, source hashes and typed
`CodeFixRequest` values. Secret-bearing report text is redacted before validation, prompting and
persistence. All 15 focused failure/sandbox tests and all 55 Checkpoint-D tests pass. A deliberate
evidence-subset mutation is killed by the invented-evidence contract test. Project-wide Ruff
check/format and strict mypy pass; the full suite passes (`1037 passed, 17 deselected`) with only
the two previously known dependency warnings.

**Dependencies:** Tasks 10 and 11

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/prompts/testing/diagnose.md`,
`tests/phases/testing/test_agent_failures.py` · **Estimated scope:** M

---

## Checkpoint D: execution and diagnosis

- [x] Tasks 10-12 acceptance criteria are green
- [x] `uv run pytest tests/phases/testing/test_sandbox_flow.py tests/phases/testing/test_agent_failures.py tests/phases/testing/test_checks.py -q`
- [x] Restart/tamper tests prove honest persisted failures and stale evidence handling
- [x] Ruff checks/format and strict mypy are green
- [ ] Human reviews failure language, uncertainty and phase ownership

---

## Task 13: Propose and accept hash-safe test revisions

**Description:** Implement P5 `revise`, preview and accept for test defects and explicit test
strengthening. Store full-file test-only edits with expected hashes, oracle/trace impact and
predicted node IDs; run selected then full tests in staging before one atomic accepted commit.

**Acceptance criteria:**

- [ ] Revision creates a reviewable proposal and changes neither tests nor HEAD before acceptance
- [ ] Accept rejects stale inputs/hashes, unsafe paths and weakened oracles while preserving current files
- [ ] Valid acceptance refreshes managed hashes and commits edits plus linked selected/full evidence once

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_revise.py -q -k 'proposal or test_revision'`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Dependencies:** Tasks 6, 9 and 12

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/prompts/testing/edit.md`,
`tests/phases/testing/test_agent_revise.py` · **Estimated scope:** M

---

## Task 14: Hand product defects to P4 and rerun safely

**Description:** Implement the developer-only “Send to code phase” handoff using the persisted
`CodeFixRequest`, the existing P4 revision boundary and workflow gates. After an approved P4 fix,
authenticate the historical failure, select only safe failed node IDs, then require a complete
run under the new source fingerprint.

**Acceptance criteria:**

- [ ] P5 never edits product source; only the explicit developer action invokes P4 with deterministic evidence
- [ ] The accepted P4 commit is recorded and the old report is authenticated only as historical selection evidence
- [ ] A passing selected rerun always leads to a linked full run; failure stops honestly without final success

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_revise.py tests/phases/testing/test_integration.py -q -k 'code_fix or rerun or handoff'`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Dependencies:** Tasks 10, 12 and 13

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`tests/phases/testing/test_agent_revise.py`,
`tests/phases/testing/test_integration.py` · **Estimated scope:** M

---

## Task 15: Guard final P5 approval against stale evidence

**Description:** Implement `TestAgent.validate_approval` through the workflow guard. Reload plan
and run sequence, recompute every canonical input, verify git authorship/history and require the
last linked record to be a current completed passing full run. The check is synchronous,
deterministic and read-only.

**Acceptance criteria:**

- [ ] Valid current evidence approves; missing/error/failing/non-final evidence refuses without mutation
- [ ] Requirement, Mermaid, code-plan, source, test, plan/report and post-run git edits each refuse focally
- [ ] The guard invokes no model, execution, write or external tool and remains correct after restart

**Verification:**

- `uv run pytest tests/phases/testing/test_approval_guard.py tests/phases/testing/test_integration.py -q`
- `uv run pytest tests/workflow/test_workflow.py -q -k guard`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Dependencies:** Tasks 2, 11 and 14

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`tests/phases/testing/test_approval_guard.py`,
`tests/phases/testing/test_integration.py` · **Estimated scope:** M

---

## Checkpoint E: developer-controlled correction and approval

- [ ] Tasks 13-15 acceptance criteria are green
- [ ] Proposal conflict, P4 handoff, selected/full sequence and approval tamper matrices pass
- [ ] `uv run pytest tests/phases/testing/test_agent_revise.py tests/phases/testing/test_approval_guard.py tests/phases/testing/test_integration.py -q`
- [ ] Ruff checks/format and strict mypy are green
- [ ] Human reviews every developer-only transition

---

## Task 16: Prove bounded mutations and exact restoration

**Description:** Implement deterministic temporary AST mutation operators, at most five mapped
mutants and cryptographically linked `MutationReport`/`DefectProof`. Run a passing baseline, a
mapped injected failure and an exact-byte-restored passing full suite without changing tracked
source or allowing evidence splicing.

**Acceptance criteria:**

- [ ] Every outcome is typed; killed/survived/equivalent/invalid scoring follows the approved formula
- [ ] Tampered file/tree/plan/test hashes, killing tests, cross-mutant evidence or failed restoration are rejected
- [ ] Tracked source is byte-identical before/after every success, timeout and error path

**Verification:**

- `uv run pytest tests/phases/testing/test_mutations.py tests/phases/testing/test_sandbox_flow.py -q -k mutation`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Dependencies:** Tasks 4, 10 and 11

**Files likely touched:** `src/aise/phases/testing/mutations.py`,
`src/aise/phases/testing/agent.py`, `tests/phases/testing/test_mutations.py`,
`tests/phases/testing/test_sandbox_flow.py` · **Estimated scope:** M

---

## Task 17: Explain testing evidence without side effects

**Description:** Implement `test-discuss` so the developer can ask about scenarios, oracle
provenance, traces, outcomes, diagnoses, coverage and mutations using only relevant sanitized
excerpts. Discussion must never run tests, write files, create proposals or commit.

**Acceptance criteria:**

- [ ] Answers cite the current plan/evidence and distinguish fact, inference and limitation
- [ ] Prompt context excludes secrets, unrelated source and unbounded raw output
- [ ] Success and model/error paths leave workspace, reports, proposals and HEAD unchanged

**Verification:**

- `uv run pytest tests/phases/testing/test_agent_revise.py -q -k discuss`
- `uv run ruff check src/aise/phases/testing tests/phases/testing`
- `uv run mypy src`

**Dependencies:** Tasks 11, 12 and 16

**Files likely touched:** `src/aise/phases/testing/agent.py`,
`src/aise/prompts/testing/discuss.md`,
`tests/phases/testing/test_agent_revise.py` · **Estimated scope:** M

---

## Checkpoint F: strength and explainability

- [ ] Tasks 16-17 acceptance criteria are green
- [ ] Controlled-defect proof and all anti-splicing tests pass
- [ ] Read-only discussion is verified against git/workspace state
- [ ] Ruff checks/format and strict mypy are green
- [ ] Human reviews mutation limits and explanation quality

---

## Task 18: Wire P5 agents and developer actions into the web shell

**Description:** Replace the tests stand-in with `TestAgent` and add explicit Run all, Re-run
failed, Analyze test strength and Send to code phase actions through existing workflow locks and
SSE progress. Preserve generic proposal accept/discard/approve gates and escaped errors.

**Acceptance criteria:**

- [ ] Approved P4 can start P5 and all new actions call only their typed workflow boundaries
- [ ] Busy/predecessor/proposal/approval gates produce readable responses and never race a second operation
- [ ] The orchestrator still cannot approve, accept proposals or send a product fix without the developer action

**Verification:**

- `uv run pytest tests/web/test_testing_story.py tests/web/test_phases.py -q -k 'action or gate or testing'`
- `uv run ruff check src/aise/web tests/web`
- `uv run mypy src`

**Dependencies:** Tasks 13-17

**Files likely touched:** `src/aise/web/agents.py`, `src/aise/web/routes/phases.py`,
`src/aise/web/projects.py`, `tests/web/test_testing_story.py` · **Estimated scope:** M

---

## Task 19: Present evidence and complete the browser story

**Description:** Build the Tests tab for plans, managed files, traces, latest selected/full state,
coverage, findings, diagnoses, proposals and mutation proof. Use accessible semantic markup,
plain escaped model/report text and trace/source links. Record real-browser evidence for the full
P5 developer journey without attempting the final cross-product redesign.

**Acceptance criteria:**

- [ ] The tab makes current/stale/error state and next action understandable without reading source
- [ ] Malicious paths, messages, report tails and model text render only as escaped text
- [ ] Browser proof covers generation, inspection, failure, fix/proposal, rerun, mutation and approval with a clean console

**Verification:**

- `uv run pytest tests/web/test_testing_story.py -q`
- `uv run aise serve` plus the P5 section of `docs/web-checklist.md`
- `uv run ruff check src/aise/web tests/web`
- `uv run mypy src`

**Dependencies:** Task 18

**Files likely touched:** `src/aise/web/views.py`, `src/aise/web/routes/pages.py`,
`src/aise/web/templates/partials/tests.html`, `tests/web/test_testing_story.py`,
`docs/web-checklist.md` · **Estimated scope:** M

---

## Checkpoint G: complete local P5 product story

- [ ] Tasks 18-19 acceptance criteria are green
- [ ] `uv run pytest tests/phases/testing tests/web/test_testing_story.py -q`
- [ ] Real browser evidence is recorded and the console is clean
- [ ] Ruff checks/format and strict mypy are green
- [ ] Human reviews functional UI quality while final visual redesign remains carried over

---

## Task 20: Verify the real hardened Docker path

**Description:** Add marked runtime tests against a real Docker daemon for pass, assertion
failure, collection error, timeout, no-network, read-only workspace, selected/full reruns and one
controlled injected defect with exact restoration. Never fall back to host execution.

**Acceptance criteria:**

- [ ] Runtime security and cleanup hold for success, failure and timeout with no host mutation
- [ ] Real JUnit/coverage parsing produces typed outcomes and count-backed line/branch evidence
- [ ] A deterministic defect fails its mapped generated test and restored source passes the full suite

**Verification:**

- `uv run pytest -m docker tests/adapters/test_run_tests.py tests/phases/testing/test_sandbox_flow.py -q`
- `uv run ruff check tests/adapters tests/phases/testing`

**Dependencies:** Tasks 10, 11, 16 and 19

**Files likely touched:** `tests/adapters/test_run_tests.py`,
`tests/phases/testing/test_sandbox_flow.py`,
`tests/phases/testing/conftest.py` · **Estimated scope:** M

---

## Task 21: Evaluate all three stored showcase cases

**Description:** Reuse stored approved P2/P4 fixtures for `todo-cli`, `library-web` and
`group-chat`. Run real P5 agents and Docker tests independently, write reports before assertions,
support `AISE_EVAL_CASES`, and record files, scenarios, oracle/trace coverage, linked runs,
line/branch coverage, mutations, defect proof, findings, calls, tokens and duration.

**Acceptance criteria:**

- [ ] All cases reuse approved upstream fixtures and spend no requirement/design/code-generation calls
- [ ] Reports survive partial/failing runs and the case filter supports safe recovery without overwriting history
- [ ] Successful evidence is complete and honest; any limitation remains an explicit finding rather than a weakened gate

**Verification:**

- `uv run pytest -m live tests/phases/testing/test_eval.py -q -s`
- `AISE_EVAL_CASES=<case> uv run pytest -m live tests/phases/testing/test_eval.py -q -s`
- Inspect generated `docs/eval/` P5 reports before marking the task complete

**Dependencies:** Tasks 19 and 20

**Files likely touched:** `tests/phases/testing/eval/cases.py`,
`tests/phases/testing/eval/harness.py`, `tests/phases/testing/eval/reporting.py`,
`tests/phases/testing/test_eval.py`, `docs/eval/` · **Estimated scope:** M

---

## Task 22: Close P5 quality gates and record final evidence

**Description:** Map all 22 specification criteria to tests/evidence, run focused coverage and
project-wide quality gates, resolve every real regression without weakening checks, and update
status documents only after Docker, live, browser and human evidence are complete.

**Acceptance criteria:**

- [ ] P5 coverage is at least 90% and every AC has deterministic, integration, Docker, browser or live evidence
- [ ] Project-wide pytest, scoped Ruff checks/format and strict mypy pass without suppressions/skips/deleted tests
- [ ] Human review is recorded before P5 is marked done; all unrelated carried-over items remain visible

**Verification:**

- `uv run pytest tests/phases/testing tests/web/test_testing_story.py --cov=src/aise/phases/testing --cov-report=term-missing -q`
- `uv run pytest -q`
- `uv run ruff check src tests`
- `uv run ruff format --check src tests`
- `uv run mypy src`

**Dependencies:** Tasks 20 and 21

**Files likely touched:** `CAPABILITY-MAP.md`, `docs/web-checklist.md`, `docs/eval/`,
`tasks/plan.md`, `tasks/todo.md` · **Estimated scope:** M

---

## Checkpoint H: P5 complete

- [ ] All 22 P5 acceptance criteria have evidence and no open P5 finding remains
- [ ] P5 line coverage is at least 90%
- [ ] Three showcase reports, real Docker proof and browser evidence are present
- [ ] Project-wide tests, Ruff checks/format and strict mypy are green
- [ ] Human review is complete and `CAPABILITY-MAP.md` reflects evidence rather than intent

---

## Carried-over project checks (tracked, not silently closed by P5)

- [ ] Human review of the complete P4 flow
- [ ] P3 click-to-comment browser item and design-refinement human review
- [ ] Previously quota-blocked P1 evaluation cases
- [ ] Human review of archived P0-P3 modules
- [ ] Remaining general browser checklist and final cross-product UI polish
- [ ] Decision on untracked, user-owned `showcases/`
- [ ] Optional provider-resilience experiment only if still needed
