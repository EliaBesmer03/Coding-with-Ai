# Archived Tasks: design-refinement (P3)

Plan: [plan.md](plan.md) · Spec: [SPEC-design-refinement.md](../../../SPEC-design-refinement.md)
Every task also clears the project-wide bar: tests pass, `ruff` and `mypy --strict` clean (gates
and commit in **one** chained command; task-list updates as a separate step), no unrelated
changes. Default tests use `ScriptedLLM`; live runs only with `-m live`.

---

## Task 1: Proposal storage and models

**Description:** `workflow/proposals.py`: `Proposal{id, phase, summary, created, base_sha,
options}` and `ProposalOption{title, explanation, impact_text, payload: dict}`;
`proposal_change`/`discard_change` (file changes committed with the workflow state) and
`load_proposal`. `artifact-store` accepts
the system path `.aise/proposals/<phase>.json`; spec updated.

**Acceptance criteria:**
- [x] A proposal round-trips through `.aise/proposals/design.json` (one commit by the system author)
- [x] Other paths under `.aise/proposals/` (sub-folders, other names, `..`) are rejected
- [x] Deleting a proposal removes the file in one commit; loading a missing one gives `None`

**Verification:** `uv run pytest tests/store tests/workflow/test_proposals.py -q`

**Dependencies:** None · **Files:** `src/aise/store/paths.py`, `src/aise/workflow/proposals.py`,
`tests/store/test_system_files.py`, `tests/workflow/test_proposals.py`,
`SPEC-artifact-store.md` · **Scope:** S

---

## Task 2: Proposals in the workflow

**Description:** `PhaseOutcome.proposal`; when an agent returns one, the workflow stores it and
sets `PhaseState.proposal_id`. New UI actions `accept_proposal(phase, option)` (calls the
agent's `accept`, then applies stale rules, removes the accepted option and deletes the
proposal when none remain) and `discard_proposal(phase)`. `approve` is refused while a
proposal is pending. Orchestrator: `change_phase` reports "proposal ready, waiting for the
developer"; no accept/discard tool. Spec updated.

**Acceptance criteria:**
- [x] AC 8: approve refused while a proposal is pending; the orchestrator has no accept/discard tool
- [x] Accept commits through the agent and marks approved later phases stale; discard changes no artefact
- [x] The pending proposal survives `Workflow.open`; an agent without `accept` makes accept fail with a clear error

**Verification:** `uv run pytest tests/workflow -q`

**Dependencies:** Task 1 · **Files:** `src/aise/workflow/{workflow,phases,state,orchestrator}.py`,
`tests/workflow/test_proposals.py`, `SPEC-workflow.md` · **Scope:** M

---

## Task 3: Edit operations and apply

**Description:** `phases/refinement/edits.py`: every edit model of the spec (discriminated by
`op`). `apply.py`: `apply(model, edits) -> Applied(model, effects, errors)`, pure and atomic per
edit; new use cases/decisions get IDs via `assign_design_ids`.

**Acceptance criteria:**
- [x] AC 1: one before/after test per edit type
- [x] An edit on a missing element (or an add that duplicates a name) is an error and changes nothing
- [x] `apply(model, [])` returns an equal model; `effects` names what each edit did

**Verification:** `uv run pytest tests/phases/refinement/test_apply.py -q`

**Dependencies:** None · **Files:** `src/aise/phases/refinement/{__init__,edits,apply}.py`,
`tests/phases/refinement/{__init__,conftest,test_apply}.py` · **Scope:** M

---

## Task 4: Rename propagation and cascades

**Description:** `RenameClass`, `RenameActor`, `RenameComponent` and operation renames through
`UpdateOperation` propagate to relations, sequences (participants, step ends, constructor and
call messages), components, nodes, decisions and types (whole word). `RemoveClass` drops its
relations and component memberships only; references elsewhere stay and become findings.

**Acceptance criteria:**
- [x] AC 2: after `RenameClass("Task", "TodoItem")` no view contains the identifier `Task`; trace index has no dangling refs
- [x] AC 3: editing one class leaves the other views byte-identical
- [x] Removing a class used in a sequence leaves the sequence as it is and `check` reports it

**Verification:** `uv run pytest tests/phases/refinement/test_propagation.py -q`

**Dependencies:** Task 3 · **Files:** `src/aise/phases/refinement/apply.py`,
`tests/phases/refinement/test_propagation.py` · **Scope:** M

---

## Task 5: New checks and element index

**Description:** In `design`: rules `duplicate-decision` and `orphan-element`;
`element_index(model) -> {view path: {mermaid identifier: element address}}` next to `render`
(the click targets of Task 10). SPEC-design updated.

**Acceptance criteria:**
- [x] AC 9 (checks): each new rule flags a crafted model; the clean todo model has no findings
- [x] The element index covers actors, use cases, classes, sequence participants, components and nodes of every view

**Verification:** `uv run pytest tests/phases/design -q`

**Dependencies:** None · **Files:** `src/aise/phases/design/{checks,render,__init__}.py`,
`tests/phases/design/{test_checks,test_render}.py`, `SPEC-design.md` · **Scope:** S

---

## Task 6: Impact of a change

**Description:** `impact.py`: `impact(before, after, requirements, states) -> Impact` with added
/ changed / renamed / removed element addresses, changed view paths, affected requirements and
the phases that become stale on accept; `Impact.text()` for the proposal.

**Acceptance criteria:**
- [x] A rename is reported as renamed (not removed + added) and lists every changed view
- [x] Requirements of changed use cases and classes are listed; approved later phases are listed as becoming stale
- [x] No change → empty impact

**Verification:** `uv run pytest tests/phases/refinement/test_impact.py -q`

**Dependencies:** Task 3 · **Files:** `src/aise/phases/refinement/impact.py`,
`tests/phases/refinement/test_impact.py` · **Scope:** S

---

## Checkpoint A: after Tasks 1–6
- [x] AC 1, 2, 3, 8 and the check part of 9 covered; all tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding

---

## Task 7: Refine and accept

**Description:** `agent.py`: `RefiningDesignAgent(DesignAgent)`. `revise(ctx, instruction)`
(focus element optional, passed in the instruction as `[focus: class:Task]`): planner
(`refinement/plan.md`) → apply → checks; errors or new error findings → planner once more with
them → proposal with one option (edits, explanation, impact, remaining findings); no commit.
`accept` re-applies the option's edits to the current model and saves `design.json` + views in
one commit (refuses with a reason when they no longer apply).

**Acceptance criteria:**
- [x] AC 4: revise returns a proposal and commits nothing; the proposal text shows edits, explanation, impact
- [x] AC 5: apply errors / new error findings → exactly one more planner call; remaining ones listed
- [x] AC 6: accept commits one commit; through the workflow an approved code phase becomes stale

**Verification:** `uv run pytest tests/phases/refinement/test_agent_refine.py -q`

**Dependencies:** Tasks 2, 4, 5, 6 · **Files:** `src/aise/phases/refinement/agent.py`,
`src/aise/prompts/refinement/plan.md`, `tests/phases/refinement/test_agent_refine.py` ·
**Scope:** M

---

## Task 8: Review suggestions

**Description:** `review(ctx)`: reviewer (`refinement/review.md`) gets model, requirements,
decision log and check findings; returns ≤ 5 suggestions; each is applied to a copy, invalid
ones dropped and reported; valid ones become the options of one proposal. Workflow action
`review(phase)` (UI only) runs it.

**Acceptance criteria:**
- [x] AC 9: ≤ 5 options; an invalid suggestion is dropped and named in the summary
- [x] AC 7: two suggestions accepted one after another both land; one that no longer applies is refused with a reason
- [x] A review without suggestions creates no proposal

**Verification:** `uv run pytest tests/phases/refinement/test_agent_review.py -q`

**Dependencies:** Task 7 · **Files:** `src/aise/phases/refinement/agent.py`,
`src/aise/prompts/refinement/review.md`, `src/aise/workflow/workflow.py`,
`tests/phases/refinement/test_agent_review.py` · **Scope:** M

---

## Checkpoint B: after Tasks 7–8
- [x] AC 4, 5, 6, 7, 9 covered (ScriptedLLM)
- [ ] Review with human before proceeding

---

## Task 9: Proposal panel and review button

**Description:** Web: `agents.py` uses `RefiningDesignAgent`. Proposal panel in the Diagrams
tab (and the rail shows "proposal pending"): summary, per option explanation, impact and one
MergeView per changed view (before = current rendering, after = rendering with the edits);
*Accept* / *Discard* buttons; *Review design* button. Routes: `POST
/p/{slug}/phases/{phase}/proposal/accept/{option}`, `…/proposal/discard`,
`…/phases/{phase}/self-review` (`GET …/review` is already "Review changes"); before/after texts
for the MergeView at `…/proposal/{option}/{before|after}/{path}`.

**Acceptance criteria:**
- [x] HTTP story: request change (chat) → proposal panel with diffs → accept → views changed, proposal gone
- [x] Discard leaves every file unchanged; approve button disabled while a proposal is pending
- [x] All proposal text is escaped

**Verification:** `uv run pytest tests/web -q`

**Dependencies:** Task 8 · **Files:** `src/aise/web/{agents.py,routes/phases.py,routes/files.py}`,
`src/aise/web/templates/partials/{proposal,diagrams,rail}.html`,
`tests/web/test_refinement_story.py` · **Scope:** M

---

## Task 10: Click-to-comment on diagram elements

**Description:** The Diagrams tab embeds the element index as JSON; `app.js` attaches click
listeners to rendered SVG nodes whose ids contain a known identifier and opens a comment box
with the address and two buttons: *Ask* (`discuss`) and *Request change* (`revise` with
`[focus: …]`). No Mermaid `click` directives. Browser checklist items added.

**Acceptance criteria:**
- [x] AC 10: the tab contains the index for every view; the comment routes accept only valid element addresses
- [x] *Request change* with a focus creates a proposal; *Ask* answers in the chat without a commit
- [ ] Browser checklist: clicking `Task` in the class diagram opens the box with `class:Task`

**Verification:** `uv run pytest tests/web -q` + browser checklist

**Dependencies:** Task 8 (Task 5 for the index) · **Files:** `src/aise/web/static/app.js`,
`src/aise/web/templates/partials/{diagrams,comment}.html`, `src/aise/web/routes/chat.py`,
`tests/web/test_comment.py`, `docs/web-checklist.md` · **Scope:** M

---

## Task 11: Live eval

**Description:** The three showcase designs are fixtures (`tests/phases/refinement/eval/designs/*.json`);
a missing one is recorded once by a P2 draft on the P2 eval requirements, then one change request each: todo "rename Task to TodoItem and add a priority",
library "members can reserve a book that is currently lent", chat "show who has read a
message". Report edits, changed views, findings, calls, time →
`docs/eval/refinement-<date>-<model>.md`. Ask before running (free-tier quota).

**Acceptance criteria:**
- [x] AC 11: each change gives an applicable proposal without error findings (or documented failures)
  (3/3 with openai/gpt-6.1-sol, 2026-11-05, 1 P3 call each; `docs/eval/refinement-2026-11-05-*`)
- [x] Report written before asserting; `AISE_EVAL_CASES` filter works
- [x] Coverage of `src/aise/phases/refinement/` ≥ 90 % in the default run (98 %)

**Verification:** `uv run pytest -m live tests/phases/refinement/test_eval.py -q`

**Dependencies:** Tasks 7–8 · **Files:** `tests/phases/refinement/eval/`,
`tests/phases/refinement/test_eval.py`, `docs/eval/` · **Scope:** M

---

## Checkpoint C: module complete
- [x] All 11 acceptance criteria covered
- [x] Coverage `src/aise/phases/refinement/` ≥ 90 % (98 %)
- [ ] CAPABILITY-MAP updated; `codegen` spec written
- [ ] Human review
