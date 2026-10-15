# Tasks: workflow

Plan: [plan.md](plan.md) · Spec: [SPEC-workflow.md](../../../SPEC-workflow.md)
Every task also has to clear the project-wide bar: tests pass, `ruff` and `mypy --strict` clean
(gate commands without pipes), no unrelated changes. No network or Docker in the default run:
phase agents are fakes, the orchestrator uses `ScriptedLLM`.

---

## Task 1: `Workspace.save_system`

**Description:** Add `Workspace.save_system(files, author, reason)` to `artifact-store` for
exactly `.aise/workflow.json` and `.aise/conversations/<name>.jsonl` (name `[a-z0-9-]+`). Same
one-commit semantics and secret check as `save`; the agent-facing `save` allowlist stays
unchanged. Spec of artifact-store updated.

**Acceptance criteria:**
- [x] `save_system` commits `.aise/workflow.json` and a conversation file in one commit with the given author
- [x] `save_system` rejects any other path (incl. `.aise/project.toml`, `.aise/conversations/../x.jsonl`, `src/x.py`); `save` still rejects `.aise/workflow.json`

**Verification:**
- [x] `uv run pytest tests/store -q`

**Dependencies:** None

**Files likely touched:** `src/aise/store/{paths,workspace}.py`, `tests/store/test_system_files.py`,
`SPEC-artifact-store.md`

**Estimated scope:** S

---

## Task 2: Phase rules

**Description:** `workflow/phases.py`: `Phase` (ordered), `Status`, `PhaseState`
(status, approved sha/by/at, stale_reason, drift_suspected, last_error, questions) and pure
functions: `can_start`, `can_approve`, `after_change(states, changed_phase, sha, files,
by_hand)` (stale downstream approved phases; drift on upstream approved phases for hand edits
to code/tests/deployment), `phase_of(kind)`.

**Acceptance criteria:**
- [x] `can_start` needs the predecessor `approved` and not stale; error messages name the blocking phase
- [x] `after_change(requirements)` marks every approved phase after it stale with sha and files; non-approved phases are untouched
- [x] Hand edit of code marks approved tests/deployment stale and sets `drift_suspected` on approved design (and requirements only via design); agent edits set no drift

**Verification:**
- [x] `uv run pytest tests/workflow/test_phases.py -q`

**Dependencies:** None

**Files likely touched:** `src/aise/workflow/{__init__,phases}.py`, `tests/workflow/test_phases.py`

**Estimated scope:** S

---

## Task 3: State and conversation persistence

**Description:** `state.py`: `WorkflowState` (version, phases, last_seen_sha) JSON load/save;
`conversation.py`: append messages per phase (`role`, `content`, `author`, `at`), read as
agent-core `Message`s. `persist(workspace, state, author, reason)` writes state + pending
conversation lines through `save_system` in one commit.

**Acceptance criteria:**
- [x] State round-trips through `.aise/workflow.json`; a missing file yields the initial state (all `not_started`)
- [x] Appended messages are committed together with the next state commit; reading returns them in order as `Message`s
- [x] A corrupted `workflow.json` raises a `WorkflowError` naming the file (no silent reset)

**Verification:**
- [x] `uv run pytest tests/workflow/test_state.py -q`

**Dependencies:** Tasks 1, 2

**Files likely touched:** `src/aise/workflow/{state,conversation}.py`, `tests/workflow/test_state.py`

**Estimated scope:** S

---

## Checkpoint A: after Tasks 1–3
- [x] AC 12 and the pure rules for AC 2, 5, 6 covered; all tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 4: Workflow core

**Description:** `workflow.py`: `Workflow.create/open` (with injected `agents`, `runner`,
`adapter`), `status()`, `subscribe()`, `start`, `revise`, `approve`, `PhaseContext`/
`PhaseOutcome`/`PhaseAgent` contract. Status transitions persisted and committed; events
(`phase`, `commit`, `error`); lock → `WorkflowBusyError`; agent exceptions restore the previous
status with `last_error` and an `error` event; outcomes with questions → `needs_input`.

**Acceptance criteria:**
- [x] AC 1–3: create/open restore state; gates enforced with `GateError`; start → working → in_review with events in order; approve commits as the developer with `approved_sha/by/at`
- [x] AC 8–10: agent failure leaves previous status + `last_error` + `error` event and the next call works; parallel call raises `WorkflowBusyError`; conversation history reaches `ctx.conversation`
- [x] A draft with questions → `needs_input`; `revise` of an approved phase → `in_review` again

**Verification:**
- [x] `uv run pytest tests/workflow/test_workflow.py -q`

**Dependencies:** Task 3

**Files likely touched:** `src/aise/workflow/{workflow,__init__}.py`,
`tests/workflow/{conftest,test_workflow}.py`

**Estimated scope:** M

---

## Task 5: Stale marking and hand edits

**Description:** After every operation, read commits since `last_seen_sha`, map their files to
phases, apply `after_change` (agent commits: stale only; the phase's own commits don't stale
itself), emit `stale` events, persist. `sync_hand_edits()`: `adopt_changes` as the developer,
then `after_change(by_hand=True)`.

**Acceptance criteria:**
- [x] AC 5: revising requirements after design and code were approved marks design and code stale with sha and file; re-approving requirements keeps it approved
- [x] AC 6: a hand edit in `src/` + `sync_hand_edits` → developer commit, tests/deployment stale, design `drift_suspected`
- [x] Nothing to adopt → `None`, state unchanged, no commit

**Verification:**
- [x] `uv run pytest tests/workflow/test_stale.py -q`

**Dependencies:** Task 4

**Files likely touched:** `src/aise/workflow/workflow.py`, `tests/workflow/test_stale.py`

**Estimated scope:** M

---

## Task 6: Orchestrator agent and chat

**Description:** `orchestrator.py`: tools `get_status`, `ask_phase`, `change_phase`,
`answer_questions`, `trace` (closures over the Workflow's unlocked internals) and the prompt
`prompts/workflow/orchestrator.md`. `Workflow.chat(message, focus)` runs it under the lock,
logs the exchange to `orchestrator.jsonl`, returns `ChatReply(text, actions)`.

**Acceptance criteria:**
- [x] AC 7: ScriptedLLM "why?" → `ask_phase` → `PhaseAgent.discuss`; change instruction → `change_phase` → `revise` + downstream stale; tool names exactly the five above
- [x] AC 4: phase in `needs_input` + chat answer → `answer_questions` → `revise` with the answers → `in_review`
- [x] Gate violations inside a tool come back to the model as tool errors (not exceptions); `ChatReply.actions` lists the tools that ran

**Verification:**
- [x] `uv run pytest tests/workflow/test_orchestrator.py -q`

**Dependencies:** Task 4 (Task 5 for the stale assertion)

**Files likely touched:** `src/aise/workflow/{orchestrator,workflow}.py`,
`src/aise/prompts/workflow/orchestrator.md`, `tests/workflow/test_orchestrator.py`

**Estimated scope:** M

---

## Checkpoint B: after Tasks 4–6
- [x] AC 1–10 covered by tests; all tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 7: Default wiring, event log, demo script, live test

**Description:** Defaults in `create/open`: `Workspace` with `PythonAdapter` extractors,
`create_runner(events=…)` forwarding `AgentEvent`s as `WorkflowEvent(kind="agent")` to
subscribers and `.aise/logs/agents.jsonl`. `examples/workflow_demo.py` with fake phase agents
and ScriptedLLM: requirements → design → code with approvals, a requirement change via chat,
prints stale phases and history. Live test (`-m live`): orchestrator with a real model picks
`ask_phase` for a "why" and `change_phase` for a change.

**Acceptance criteria:**
- [x] AC 11: default-wired workflow lists code elements in the trace index and writes agent events to the log and to subscribers
- [x] Demo runs and prints the stale phases and the git history
- [x] Coverage of `src/aise/workflow/` ≥ 90 % (98 %)

**Verification:**
- [x] `uv run pytest tests/workflow -q` and `uv run pytest --cov=aise.workflow --cov-report=term-missing`
- [x] Manual: `uv run python examples/workflow_demo.py`
- [x] `uv run pytest -m live tests/workflow -q` (Ollama, qwen3.6:27b: 2/2 passed in 4.5 min)

**Dependencies:** Tasks 5, 6

**Files likely touched:** `src/aise/workflow/workflow.py`, `examples/workflow_demo.py`,
`tests/workflow/{test_wiring,test_live}.py`

**Estimated scope:** M

---

## Checkpoint C: module complete
- [x] All 12 acceptance criteria covered by passing tests
- [x] Coverage `src/aise/workflow/` ≥ 90 % (98 %)
- [x] CAPABILITY-MAP updated
- [x] `web-shell` spec written
- [ ] Human review (incl. checkpoints A and B, collected during /build auto)
