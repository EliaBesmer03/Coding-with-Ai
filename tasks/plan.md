# Implementation Plan: requirements (P1)

Module: `requirements` (see [CAPABILITY-MAP.md](../CAPABILITY-MAP.md), spec
[SPEC-requirements.md](../SPEC-requirements.md)). Tasks with full acceptance criteria and
verification steps: [todo.md](todo.md). Finished plans: [archive/](archive/).

## Carried over

- [x] agent-core: live tests against a cloud model — Gemini free tier, 2026-10-15: all 6 live
  tests (core + orchestrator) pass in 82 s. Course keys (Anthropic) still to add later.
- [ ] Human review of artifact-store, python-adapter, workflow and web-shell
  ([store](archive/artifact-store/todo.md), [adapter](archive/python-adapter/todo.md),
  [workflow](archive/workflow/todo.md), [web-shell](archive/web-shell/todo.md)).
- [ ] web-shell: browser checklist `docs/web-checklist.md` (needs a human in a real browser).
- [ ] UI polish at the end of the project (developer feedback 2026-10-15: layout not yet
  convincing; functionality first, visual design later).

## Overview

The first real phase agent: P1 turns a vague description into `requirements.md`. An analyst
agent asks blocking questions first; a writer drafts; deterministic checks plus a critic agent
review the draft and the writer improves it once; the code assigns stable IDs. A small live
eval set measures the quality. The web app switches its requirements phase from the stand-in to
this agent.

## Dependency Graph

```
Task 1  models + deterministic checks (pure)          Task 2  ID policy: assign_ids + history
   │                                                      │
   └──────────────┬───────────────────────────────────────┘
                  │
Task 3  agent: analyst → blocking questions (≤2 rounds) → writer → assign_ids → save
   │        (prompts analyst, writer)
   ├── Task 4  review round: checks + critic → one writer revision → remaining findings
   │              (prompt critic)
   │      └── Task 5  revise existing document, discuss, failure behaviour
   │                     └── Task 6  web wiring (real P1 agent, banner) + HTTP story
   └──────────────────────────────── Task 7  eval set + live runner + report
```

Tasks 1 and 2 are independent (parallel). Task 7 needs Tasks 3–5.

## Architecture Decisions

- **Three small agents, one orchestration function.** `RequirementsAgent` calls agent-core's
  `run_structured` with three `AgentSpec`s (analyst, writer, critic) and keeps the control flow
  (question rounds, review round) in plain Python — deterministic and testable with
  `ScriptedLLM`.
- **Question rounds are counted from the phase conversation**, not stored separately: each
  blocking-question outcome leaves an assistant message with a marker the agent recognises.
  Restarting the app keeps the count.
- **The writer works with "draft requirements", not final ones**: `RequirementDraft` has
  `existing_id: str | None`; `assign_ids` turns drafts into `Requirement`s. The model's output
  never contains final IDs.
- **"Highest ever used" IDs from git history** (`history("requirements.md")` + `read_at`),
  computed once per operation; no change to the file format.
- **Checks are pure functions** over `RequirementsDoc` + the source text (description +
  developer answers), so they can run in the agent, in tests and in the eval.
- **Eval cases as data** (`tests/phases/requirements/eval/cases.py`) with hard expectations
  (asks / does not ask) and soft metrics (findings, invented sources) written to
  `docs/eval/requirements-<date>-<model>.md`.

## Task List

### Phase 1: Foundations
- [x] Task 1: Models and deterministic checks
- [x] Task 2: ID policy

### Checkpoint A: after Tasks 1–2
- [x] AC 5 and 7 (pure part) covered; `ruff`, `mypy` clean
- [ ] Review with human before continuing

### Phase 2: The agent
- [x] Task 3: Blocking questions and first draft
- [x] Task 4: Review round (checks + critic)
- [x] Task 5: Revise, discuss, failures

### Checkpoint B: after Tasks 3–5
- [x] AC 1–9 covered by tests (ScriptedLLM)
- [ ] Review with human before continuing

### Phase 3: Integration and evaluation
- [x] Task 6: Web wiring and HTTP story
- [ ] Task 7: Eval set and live report

### Checkpoint C: module complete
- [x] AC 1–10 covered by tests
- [ ] AC 11: full green live eval (4/6 so far; 2 cases blocked by Gemini overload/quota)
- [x] Coverage of `src/aise/phases/requirements/` ≥ 90 % (100 %)
- [x] CAPABILITY-MAP updated
- [ ] Next spec (`design`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Small local model asks irrelevant or too many questions | Med | Analyst prompt with explicit "blocking" criteria and examples; hard cap of 2 rounds; eval measures it |
| Writer ignores the critic / repeats issues | Med | Only one review round; remaining findings shown, not hidden; eval reports them |
| Model invents `source` quotes | Med | `unknown-source` rule against description + answers; reported in summary and eval |
| Structured output too large for small models (many requirements) | Med | Compact schemas; agent-core repair retries; eval on the local model reveals limits |
| Live eval slow/expensive (reasoning role on local 27b) | Med | Eval only with `-m live`; ask before running the full set; case-level filter |
| German/English vague-term lists incomplete | Low | Lists in one place, extended when the eval shows misses |

## Open Questions

None. Showcase topics are provisional in [SPEC-requirements.md](../SPEC-requirements.md).
