# Archived Implementation Plan: codegen (P4)

Archived when P5 planning started on 2026-11-06. Unresolved human-review and project-wide items
were carried into `tasks/plan.md`; archiving does not mark them complete.

Module: `codegen` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), approved spec
[SPEC-codegen.md](../../../SPEC-codegen.md)). Full task acceptance criteria and verification:
[todo.md](todo.md). The previous P3 plan is preserved in
[../design-refinement/](../design-refinement/).

## Carried over

These items remain visible and are not silently treated as P4 implementation work:

- [ ] design-refinement: human review and browser check that clicking `Task` in the class
  diagram opens the comment box for `class:Task`
  ([archive](../design-refinement/todo.md)).
- [ ] requirements: rerun the two live-eval cases previously blocked by provider quota
  (`AISE_EVAL_CASES=vague-todo,todo-de`)
  ([archive](../requirements/todo.md)).
- [ ] Human review of artifact-store, python-adapter, workflow, web-shell, requirements,
  design and design-refinement ([archive](../)).
- [ ] Complete the general real-browser checklist in `docs/web-checklist.md`.
- [ ] Full UI redesign and polish at the end of the project: the current functional shell is not
  presentation-quality and must become a coherent, high-end software product (developer
  reconfirmed 2026-11-05).
- [ ] Optional resilience: evaluate a second free provider only if the current course provider
  remains unreliable.
- [ ] Decide whether the untracked `showcases/todo-demo/` generated through the web app belongs
  in version control; P4 must not modify or delete it.

## Overview

P4 replaces the code stand-in with a real multi-agent code phase. It consumes only approved
requirements and the approved `DesignModel`, plans a Python package, generates one design
component at a time, checks the complete result against the design and trace graph, asks a
reviewer for semantic omissions, permits one targeted repair, and commits only a warning-only
or clean result. Later changes are hash-safe proposals that the developer previews and accepts
or discards. Generated code is parsed but never imported or executed on the host.

The implementation is deliberately split at stable contracts: models and path ownership first,
then pure planning/rendering/checking/edit logic, then agent orchestration, and finally workflow,
web and live evaluation. Every task is independently testable and sized to touch at most about
five files.

## Dependency Graph

```text
Task 1  pyproject.toml belongs to CODE; stale propagation follows code ownership
Task 2  public CodePlan/RuntimeSpec/finding/file/edit contracts
   └── Task 3  plan validation, component order and public dependency contracts
          ├── Task 4  deterministic pyproject/README + load_runtime
          └── Task 5  code checks: inventory, syntax, completeness, safety
                 └── Task 6  class/relation/component alignment
                        └── Task 7  sequence calls and trace coverage
Task 2  ── Task 8  hash-safe add/replace/delete edits and previews

Tasks 3, 4, 7
   └── Task 9  planner + component writers produce an in-memory draft
          └── Task 10 reviewer + one repair + atomic initial save
Task 8, Task 10
   └── Task 11 revision proposals, conflict-safe accept and discussion
          └── Task 12 workflow/web integration and browser proof
                 └── Task 13 three-case live evaluation and final quality gates
```

Tasks 1 and 2 can proceed independently. Task 4 can proceed after Task 2 while Task 3 is being
finished. Task 8 is independent of the static-check chain after Task 2.

## Architecture Decisions

- **Approved design is the generation boundary.** Code-agent prompts receive approved
  requirements, approved design slices and decisions; they never receive the initial workspace
  description. A design error or missing essential runtime decision stops generation.
- **Public contracts precede orchestration.** `CodePlan`, `RuntimeSpec`, `CodeFinding`, edits,
  `check_plan`, `check_code` and `load_runtime` are implemented as stable module boundaries
  before the agent uses them.
- **Runtime metadata remains lossless.** The approved AC 4 requires environment-variable names
  to survive `load_runtime()`. Therefore `ProjectSpec` receives the backward-compatible field
  `required_env: list[str] = []`; no existing adapter method changes.
- **Revision checks reuse the approved generation plan.** The complete validated `CodePlan` is
  persisted as deterministic JSON under `[tool.aise.codegen]` in the initial code commit and
  reloaded through `load_plan()`. Runtime consumers remain compatible with older metadata;
  revisions never replan or infer the plan from generated source.
- **Agents propose; deterministic code decides.** Models may return plans, source files,
  findings or edits. Path checks, TOML/README rendering, source parsing, alignment checks,
  hash checks and commits remain deterministic.
- **One bounded repair pass.** Every component with an error receives at most one targeted
  editor call. Remaining errors abort without an artefact commit; warnings are recorded in the
  summary and generated README.
- **No host execution in P4.** `PythonAdapter.code_model()` parses in-memory files. Importing,
  executing and behaviourally testing generated code belongs to P5's Docker boundary.
- **Revisions are optimistic and atomic.** Full-file edits carry expected SHA-256 values and a
  design fingerprint. Accept revalidates both, reruns all checks and commits all changes once.
- **Tests prove the contracts at each layer.** Pure tests cover models, planning, rendering,
  checking and edits; `ScriptedLLM` tests exact agent calls; integration tests use real git,
  workflow, adapter and web routes; only the marked eval uses real models.

## Task List

### Phase 1: Contracts and generation plan

- [x] Task 1: Correct artefact ownership and stale propagation
- [x] Task 2: Public codegen models and boundary validation
- [x] Task 3: Plan validation, ordering and component contracts

### Checkpoint A: after Tasks 1–3

- [x] AC 3 path/reference/coverage/dependency failures are focused and deterministic
- [x] `pyproject.toml` changes behave as code changes in workflow state
- [x] Focused tests, Ruff and strict mypy are green
- [x] Human reviews the public contracts

### Phase 2: Deterministic artefacts and static proof

- [x] Task 4: Deterministic metadata rendering and runtime loading
- [x] Task 5: Source inventory, syntax, completeness and safety checks
- [x] Task 6: Class, operation, relation and component alignment

### Checkpoint B: after Tasks 4–6

- [x] AC 4, 5, 7 and the non-behavioural parts of AC 9 are covered without an LLM
- [x] `ProjectSpec.required_env` is backward-compatible and documented
- [x] Focused tests, Ruff and strict mypy are green; human reviews finding semantics

### Phase 3: Behaviour, traceability and in-memory generation

- [x] Task 7: Sequence-call and traceability checks
- [x] Task 8: Hash-safe file edits and proposal previews
- [x] Task 9: Planner and component-writer pipeline

### Checkpoint C: after Tasks 7–9

- [x] AC 6, 8 and the pure conflict/security parts of AC 12 and 16 are covered
- [x] In-memory generation uses approved inputs and exact dependency contracts only
- [x] Focused tests, Ruff and strict mypy are green; human reviews prompts and call budgets

### Phase 4: Agent completion and developer control

- [x] Task 10: Reviewer, one repair pass and atomic initial draft
- [x] Task 11: Revision proposals, safe accept and code discussion
- [x] Task 12: Workflow, trace and web integration

### Checkpoint D: after Tasks 10–12

- [x] AC 1, 2 and 10–16 pass with `ScriptedLLM` and real workspace/workflow/web integration
- [x] Browser checklist proves source inspection, trace navigation and proposal accept/discard
- [x] Default suite, scoped Ruff and strict mypy are green
- [ ] Human reviews the complete P4 story

### Phase 5: Evaluation and completion

- [x] Task 13: Live evaluation, coverage and final evidence

### Checkpoint E: module complete

- [x] All 18 P4 acceptance criteria are covered
- [x] Coverage of `src/aise/phases/codegen/` is at least 90%
- [x] `todo-cli`, `library-web` and `group-chat` have honest recorded P4 results
- [x] Project-wide pytest, Ruff formatting/checks and strict mypy are green
- [x] CAPABILITY-MAP marks P4 done; P5 spec is the next approved planning boundary
- [ ] Human review completed; carried-over items remain visible until separately closed

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Static type/relation comparison rejects valid Python spellings or accepts incompatible ones | High | Central normalisation helpers; one positive and one negative fixture per supported form; warnings only for explicitly best-effort call resolution |
| Large component prompts leak unrelated internals or exceed context | High | Generate in dependency order; pass one design slice plus public `CodeContract`s only; prompt-content assertions |
| Generated source is syntactically valid but semantically a placeholder | High | Deterministic placeholder rules plus reviewer focused on acceptance behaviour; one bounded repair; errors block save |
| A revision overwrites a hand edit or a newer design | High | Expected hashes plus proposal base/design fingerprint; revalidate current files and rerun checks immediately before save |
| `pyproject.toml` ownership change creates wrong stale state | Med | Dedicated store/workflow regression tests before codegen orchestration |
| Proposal preview assumes diagrams instead of arbitrary text files | Med | Keep the existing `Previews` protocol and test source, resource, README and TOML paths through the generic route |
| Real-model quota or malformed outputs make the eval incomplete | Med | Stored P2 fixtures, per-case filter, report written before assertions, honest failure evidence |
| P4 grows into P5/P6/P7 | Med | Never execute code, generate tests/deploy files or repair arbitrary hand drift; enforce path/kind boundaries in tests |

## Open Questions

None. The approved spec and this plan define the P4 boundary. The discovered consistency
corrections are the backward-compatible `ProjectSpec.required_env` field required by AC 4 and
the approved persistence of the validated `CodePlan` required for Task 11 restart safety.
