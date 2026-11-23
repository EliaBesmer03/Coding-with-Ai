# Implementation Plan: testing (P5)

Status: **approved for implementation** (2026-11-06)

Module: `testing` (see [CAPABILITY-MAP.md](../CAPABILITY-MAP.md), specification
[SPEC-testing.md](../SPEC-testing.md)). Full task acceptance criteria and verification live in
[todo.md](todo.md). The completed P4 build plan and its carried-over review items are preserved in
[archive/codegen/](archive/codegen/).

## Carried over

These items remain visible and are not silently treated as P5 implementation work:

- [ ] Human review of the complete P4 draft/revise/discuss/approve flow
  ([archive](archive/codegen/todo.md)).
- [ ] P3 click-to-comment browser item and design-refinement human review
  ([archive](archive/design-refinement/todo.md)).
- [ ] Previously quota-blocked P1 live-evaluation cases
  ([archive](archive/requirements/todo.md)).
- [ ] Human review of the archived P0-P3 modules.
- [ ] Complete the remaining general browser checklist in `docs/web-checklist.md`.
- [ ] Full UI redesign and polish at the end of the project. P5 makes its workflow complete and
  usable, but the final cross-product visual redesign remains a separate project-end activity.
- [ ] Decide whether the user-owned, untracked `showcases/` output belongs in version control;
  P5 must not modify, stage or delete it.
- [ ] Evaluate a second provider only if the current course provider remains unreliable.

## Overview

P5 replaces the tests stand-in with a real multi-agent testing phase. It derives reviewable
pytest scenarios and strong oracles from approved requirements and design, binds them to the
approved P4 code, executes generated tests only in the hardened Docker adapter, persists honest
run/coverage/failure evidence, routes product defects back to P4, supports hash-safe test
revisions and selective-plus-full reruns, and proves test strength with a bounded mutation flow.

Implementation is ordered by trust boundary. Workflow and adapter provider contracts land first;
canonical models, fingerprints and checks follow; only then do model-driven generation,
execution, diagnosis, revisions, mutation analysis and the web story build on those foundations.
Every task is intended for one focused session and touches at most about five files.

## Dependency Graph

```text
Task 1  workflow conversation provenance
   └── Task 6  developer-oracle and adoption validation

Task 2  workflow approval guard
   └── Task 15 P5 approval integrity

Task 3  typed adapter failures + branch coverage
   ├── Task 10 sandbox execution and run sequences
   └── Task 11 coverage/report validation

Task 4  public P5 models
   ├── Task 5  canonical artefacts and fingerprints
   │      └── Task 6  plan/oracle/adoption validation
   ├── Task 7  test source and trace checks
   └── Task 16 mutation and defect proof

Tasks 5-7
   └── Task 8  planner/writer in-memory suite
          └── Task 9  reviewer/repair of the candidate suite
                 └── Task 10 execution and atomic persistence
                        ├── Task 11 coverage/report checks
                        └── Task 12 diagnosis and ownership

Tasks 6, 9, 12
   └── Task 13 test-revision proposals
          └── Task 14 P4 fix handoff and reruns
                 └── Task 15 approval integrity

Tasks 10-12
   ├── Task 16 mutation/defect proof
   └── Task 17 read-only discussion

Tasks 13-17
   └── Task 18 web actions and agent wiring
          └── Task 19 evidence UI and browser story
                 ├── Task 20 real Docker verification
                 └── Task 21 three-case live evaluation
                        └── Task 22 final quality evidence
```

Tasks 1 and 3 can be implemented in parallel because they affect separate provider modules.
After Task 4 fixes the public P5 contracts, Tasks 5 and 7 can proceed independently. Task 11 can
run beside Task 12 once Task 10 is stable. Other tasks are intentionally sequential because they
share `TestAgent` orchestration or persisted evidence contracts.

## Architecture Decisions

- **Requirements and design define expected behaviour.** Code is invocation context, never the
  sole oracle. Missing or contradictory expected behaviour stops generation with a question.
- **Provider contracts land before P5 consumers.** Workflow exposes exact conversation provenance
  and an optional deterministic approval guard; the Python adapter emits typed execution stages
  and count-backed branch coverage.
- **Canonical bytes make evidence auditable.** Requirement, Mermaid, plan, source, managed-test,
  conversation, proposal and report fingerprints follow the algorithms approved in the spec.
- **Existing tests require explicit adoption.** P5 proposes exact file hashes and scenario
  mappings; only the developer-only proposal action can authorize them.
- **Generated code never runs on the host.** Candidate tests run from an isolated staged snapshot
  in Docker with no network, read-only source, resource limits and bounded reports.
- **Failure evidence remains honest.** Failed runs and typed execution errors are persisted;
  malformed output never becomes a fabricated `TestReport`.
- **Phase ownership is strict.** P5 may propose test changes. Product-code fixes remain P4-owned
  and require an explicit developer handoff and approval before P5 reruns them.
- **Fast feedback is not final proof.** Selected reruns are linked to a required passing full run;
  the approval guard recomputes all current fingerprints immediately before approval.
- **Mutation is bounded evidence.** At most five deterministic temporary mutations are measured;
  C7 requires a cryptographically linked baseline, injected failure and restored full pass.
- **P5 UI work is functional product work, not the final redesign.** The Tests tab must make the
  complete flow understandable and accessible; final visual polish remains carried over.

## Task List

### Phase 1: Provider trust boundaries

- [x] Task 1: Preserve exact developer-conversation provenance
- [x] Task 2: Add deterministic phase-approval guards
- [x] Task 3: Expose typed test execution and branch coverage

### Checkpoint A: provider contracts

- [x] Public additions are backward-compatible and focused provider tests pass
- [x] Current developer input is visible before agent execution without changing old prompts
- [x] Approval refusal and all four execution-error stages are deterministic
- [x] Ruff and strict mypy are green for changed provider code

### Phase 2: Canonical P5 contracts

- [x] Task 4: Publish bounded testing models
- [x] Task 5: Render, load and fingerprint testing artefacts
- [x] Task 6: Validate plans, oracles and adopted tests

### Checkpoint B: trustworthy plans

- [x] Valid plans round-trip byte-stably and invalid provenance/path/hash cases fail clearly
- [x] Requirement, design, code-plan, source and test fingerprints react to exact-byte changes
- [x] Existing tests cannot be run or edited before explicit proposal acceptance
- [x] Focused P5 model/planning tests, Ruff and strict mypy are green

### Phase 3: Generated suite

- [x] Task 7: Enforce source, trace, oracle and security checks
- [x] Task 8: Plan and write an in-memory test suite
- [x] Task 9: Review and repair the candidate suite

### Checkpoint C: initial generation

- [x] Approved inputs produce a checked suite with exact scenario/trace mappings
- [x] Call budgets and one-repair maximum are proven with `ScriptedLLM`
- [x] Missing oracles and remaining errors leave the workspace unchanged; valid candidates are ready for Task 10
- [x] Focused P5 generation tests, Ruff and strict mypy are green

### Phase 4: Execution and diagnosis

- [x] Task 10: Execute staged tests and persist linked run evidence
- [x] Task 11: Validate coverage, reports and current evidence
- [x] Task 12: Diagnose failures and assign phase ownership

### Checkpoint D: honest failure evidence

- [x] Passing, failing, timeout and every infrastructure/report error survive restart honestly
- [x] Aggregate coverage is recomputed from counts and stale reports cannot appear current
- [x] Diagnoses cite sanitized evidence and never modify artefacts
- [x] Focused execution/diagnosis tests, Ruff and strict mypy are green

### Phase 5: Developer-controlled correction

- [x] Task 13: Propose and accept hash-safe test revisions
- [x] Task 14: Hand product defects to P4 and rerun safely
- [x] Task 15: Guard final P5 approval against stale evidence

### Checkpoint E: correction and approval

- [x] Test-only proposals remain atomic and conflict-safe
- [x] P4 fixes produce linked selected/full P5 evidence without treating history as current
- [x] Approval refuses every post-run requirement/design/code/test change
- [x] Integration and workflow tests, Ruff and strict mypy are green
- [ ] Human review of every developer-only transition

### Phase 6: Test-strength evidence

- [x] Task 16: Prove bounded mutations and exact restoration
- [x] Task 17: Explain testing evidence without side effects

### Checkpoint F: strength and explainability

- [x] Mutation evidence rejects cross-suite, cross-plan and cross-mutant splicing
- [x] The controlled defect fails a mapped test and restored bytes pass the full suite
      (deterministic adapter and real Docker)
- [x] Discussion changes no file, commit, run or proposal
- [x] Focused mutation/discussion tests, Ruff and strict mypy are green
- [ ] Human review of mutation limits and explanation quality

### Phase 7: Product integration

- [x] Task 18: Wire P5 agents and developer actions into the web shell
- [ ] Task 19: Present evidence and complete the browser story

### Checkpoint G: complete local P5 story

- [x] The Tests tab supports generation, inspection, diagnosis, correction, rerun and approval
- [x] Model/report text is escaped and actions obey workflow locks and developer-only gates
- [x] Automated web tests pass; the P5 browser checklist section is written
- [ ] Real-browser evidence and human UI review remain open

### Phase 8: Runtime and evaluation proof

- [x] Task 20: Verify the real hardened Docker path
- [ ] Task 21: Evaluate all three stored showcase cases
- [ ] Task 22: Close P5 quality gates and record final evidence

### Checkpoint H: module complete

- [ ] All 22 P5 acceptance criteria have mapped evidence
- [x] P5 implementation coverage is at least 90% (91% measured 2026-11-06)
- [x] Project-wide pytest, scoped Ruff checks/format and strict mypy are green
- [ ] Three honest live reports and real-browser evidence exist (blocked: P4 source fixtures absent;
      browser surface unavailable)
- [ ] Human review is complete before `CAPABILITY-MAP.md` marks P5 done
- [ ] Carried-over project items remain open until separately completed

## Acceptance-Criteria Coverage

| P5 criteria | Primary tasks |
|---|---|
| AC 1-4: gate, typed plan, trace completeness, sourced oracles | 1, 4-8 |
| AC 5-8: test quality, trace/code mapping, atomic generation, sandbox | 7-10 |
| AC 9-11: reports, typed failures, diagnoses | 3, 10-12 |
| AC 12-14: test proposals, P4 handoff, rerun sequence | 13-14 |
| AC 15-16: coverage and mutation proof | 11, 16, 20 |
| AC 17-20: discussion, web flow, security, approval guard | 2, 15, 17-19 |
| AC 21-22: quality gates and three-case evaluation | 20-22 |

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Generated tests encode current implementation instead of approved behaviour | High | Typed oracle provenance, requirement/design-first prompts, deterministic oracle checks and human review |
| Evidence is stale or can be combined from unrelated runs | High | Canonical fingerprints, linked sequences, git provenance and immediate pre-approval validation |
| Generated tests escape the workspace or reach host/network resources | High | Staged read-only Docker execution, typed paths, no host fallback, limits and hostile fixture tests |
| Existing developer tests are overwritten or silently claimed | High | Proposal-only adoption with exact bytes/mapping and later hash-safe revisions |
| P5 changes product code merely to make tests pass | High | Typed ownership diagnosis and explicit developer-only P4 handoff |
| Coverage or mutation score becomes a vanity metric | Med | Count-backed coverage, trace/oracle requirements, bounded mutation proof and honest survivor reporting |
| Shared workflow/adapter changes regress P0-P4 | High | Provider changes first, backward-compatible contracts and full project regression checkpoints |
| Real Docker/model availability delays final evidence | Med | Deterministic default fakes, marked Docker/live suites, per-case recovery and reports written before assertions |
| P5 UI work expands into the final redesign | Med | Deliver complete accessible functionality now; keep cross-product visual redesign as an explicit carried-over item |

## Open Questions

None. The P5 specification fixes the product and technical boundary. This plan requires human
approval before `/build` starts Task 1.
