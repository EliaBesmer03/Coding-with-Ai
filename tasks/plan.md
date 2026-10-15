# Implementation Plan: workflow

Module: `workflow` (see [CAPABILITY-MAP.md](../CAPABILITY-MAP.md), spec
[SPEC-workflow.md](../SPEC-workflow.md)). Tasks with full acceptance criteria and verification
steps: [todo.md](todo.md). Finished plans: [archive/](archive/).

## Carried over

- [ ] agent-core: live tests and `examples/hello_agent.py` against a cloud model once the
  course API keys are in `.env` ([archive](archive/agent-core/todo.md)).
- [ ] artifact-store: human review, esp. `paths.py`, `requirements.py`, `trace.py`
  ([archive](archive/artifact-store/todo.md)).
- [ ] python-adapter: human review, esp. `sandbox.py`, `python/testing.py`, `python/resolve.py`
  ([archive](archive/python-adapter/todo.md)).

## Overview

Build the conductor: five gated phases with `stale`/`drift_suspected` marking, persisted and
committed state and conversations, a `Workflow` facade for the UI (start, revise, approve,
chat, sync hand edits, events), and the orchestrator agent whose tools delegate to phase
agents. Phase modules do not exist yet, so everything is built and tested against fake
`PhaseAgent`s and `ScriptedLLM`; the real phase agents plug in later through `PhaseAgent`.

## Dependency Graph

```
Task 1  store: Workspace.save_system for .aise/workflow.json + conversations   (artifact-store)
Task 2  phases.py: order, statuses, transitions, stale/drift rules (pure)
   │
   └── Task 3  state.py + conversation.py: load/save/commit via save_system
          │
          └── Task 4  Workflow core: create/open/status, start/revise/approve,
                 │        gates, events, lock, error handling (fake PhaseAgents)
                 ├── Task 5  stale on artefact commits + sync_hand_edits (drift)
                 └── Task 6  orchestrator agent + chat + needs_input answers
                        └── Task 7  default wiring, event log, demo script, live test
```

Tasks 1 and 2 are independent (parallel). Tasks 5 and 6 both need Task 4 and can run in
parallel.

## Architecture Decisions

- **Transition rules are pure functions** (`phases.py`) over a state value; `Workflow` applies
  them and persists. Every rule is unit-tested without git or LLMs.
- **One lock per Workflow instance** (`asyncio.Lock`, non-blocking acquire) → a second
  operation raises `WorkflowBusyError` instead of queueing silently; the UI disables buttons.
- **Stale detection from commits, not from agent claims.** After each operation (and in
  `sync_hand_edits`) the workflow looks at the files of new commits since the last recorded
  sha, maps them to phases via `ArtifactKind`, and applies the stale/drift rules. Agents cannot
  forget to report a change.
- **Agent author vs developer author.** Phase agents commit as `<phase>-agent`; status commits
  as `aise`; approvals and adopted hand edits as the developer (`developer_author()` default).
- **Orchestrator tools are closures over the Workflow** that call the same internal methods as
  the UI actions (minus approve), so both paths obey the same gates and locks. The orchestrator
  runs inside the lock; its tools call the unlocked internals.
- **Injectable wiring:** `Workflow.create/open` accept `runner`, `adapter`, `agents`; defaults
  are `create_runner()` and `PythonAdapter()`. Tests never touch the network.

## Task List

### Phase 1: Foundations
- [x] Task 1: `Workspace.save_system`
- [x] Task 2: Phase rules
- [x] Task 3: State and conversation persistence

### Checkpoint A: after Tasks 1–3
- [x] Acceptance criterion 12 and the pure rules for AC 2, 5, 6 covered; `ruff`, `mypy` clean
- [ ] Review with human before continuing

### Phase 2: Workflow
- [x] Task 4: Workflow core
- [x] Task 5: Stale marking and hand edits
- [x] Task 6: Orchestrator agent and chat

### Checkpoint B: after Tasks 4–6
- [x] Acceptance criteria 1–10 covered by tests
- [ ] Review with human before continuing

### Phase 3: Wiring and closing
- [x] Task 7: Default wiring, event log, demo script, live test

### Checkpoint C: module complete
- [x] All 12 acceptance criteria of SPEC-workflow covered by passing tests
- [x] Coverage of `src/aise/workflow/` ≥ 90 % (98 %)
- [x] CAPABILITY-MAP updated
- [ ] Next spec (`web-shell`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Orchestrator calls the wrong tool or loops | High | Narrow tool set, `max_steps`, tool results returned to the model on error; live test for the two main intents; chat reply lists the tools that ran |
| Free text tries to make the orchestrator approve or write files | High | No such tools exist; test asserts the tool list; approve only via `Workflow.approve` |
| Stale rules wrong in edge cases (revise approved phase, re-approve, hand edits) | Med | Pure-function tests per phase and per edge case before the Workflow uses them |
| Too many/confusing system commits | Low | Accepted by decision; clear commit messages ("design → in review") |
| Phase agents (later modules) violate the contract | Med | `PhaseAgent` protocol + fakes define the expected behaviour; errors become `last_error` |
| Concurrency between UI requests | Med | Per-workspace lock with `WorkflowBusyError` |

## Open Questions

None. Decisions are recorded in [SPEC-workflow.md](../SPEC-workflow.md).
