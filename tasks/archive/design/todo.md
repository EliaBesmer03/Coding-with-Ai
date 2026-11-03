# Tasks: design (P2)

Plan: [plan.md](plan.md) · Spec: [SPEC-design.md](../../../SPEC-design.md)
Every task also clears the project-wide bar: tests pass, `ruff` and `mypy --strict` clean (gates
and commit in **one** chained command; task-list updates as a separate step), no unrelated
changes. Default tests use `ScriptedLLM`; live runs only with `-m live`.

---

## Task 1: Allow `design/design.json`

**Description:** `artifact-store` accepts `design/design.json` as kind `DIAGRAM` (so it belongs to
the design phase for stale/drift); other JSON files in `design/` stay rejected. Spec updated.

**Acceptance criteria:**
- [x] `save` accepts `design/design.json`; `kind_of` → `DIAGRAM`
- [x] `design/other.json`, `design/sub/design.json` stay rejected

**Verification:** `uv run pytest tests/store -q`

**Dependencies:** None · **Files:** `src/aise/store/paths.py`, `tests/store/test_paths.py`,
`SPEC-artifact-store.md` · **Scope:** XS

---

## Task 2: Design model and ID policy

**Description:** `phases/design/model.py`: the Pydantic `DesignModel` from the spec plus
`load_model(workspace)` / `model_text(model)` (stable JSON). `ids.py`: `assign_design_ids(model,
previous, highest)` for `UC-n` and `D-n` (keep valid existing IDs, number new ones above the
highest ever used in `design.json`'s history, never reuse).

**Acceptance criteria:**
- [x] Model round-trips through `design/design.json`; `load_model` is `None` without the file and raises a readable error for an invalid one
- [x] New use cases/decisions get the next IDs above the highest ever used; existing IDs stay; invented ones become new
- [x] References to renumbered use cases inside the model (sequences, decisions) follow the new IDs

**Verification:** `uv run pytest tests/phases/design/test_model.py -q`

**Dependencies:** None · **Files:** `src/aise/phases/design/{__init__,model,ids}.py`,
`tests/phases/design/test_model.py` · **Scope:** M

---

## Task 3: Rendering the five views

**Description:** `render.py`: `render(model) -> {path: text}` for `design/use-case.mmd`,
`design/class.mmd`, `design/sequence-<name>.mmd` per sequence, `design/component.mmd`,
`design/deployment.mmd`, each with `@trace` tags as in the spec; deterministic; identifiers
sanitised, labels quoted/escaped, directives impossible.

**Acceptance criteria:**
- [x] Golden snippets for each view type of a small todo model; rendering twice gives identical text
- [x] Names with spaces, quotes, `%%{init}`, `click x call evil()`, `classDef` end up as harmless text or sanitised identifiers
- [x] A workspace saved with these views: `where("REQ-1")` reaches use case and class, `where("UC-1")` reaches the sequence

**Verification:** `uv run pytest tests/phases/design/test_render.py -q`

**Dependencies:** Task 2 · **Files:** `src/aise/phases/design/render.py`,
`tests/phases/design/test_render.py` · **Scope:** M

---

## Task 4: Consistency checks

**Description:** `checks.py`: `check(model, requirements, files=None) -> list[Finding]` with the
nine rules of the spec; every finding carries its `stage` (use cases, domain, behaviour,
architecture).

**Acceptance criteria:**
- [x] Each rule flags a crafted model and a clean model has no findings
- [x] `hand-edited-view` compares given files with `render(model)`
- [x] Findings name the stage that must fix them

**Verification:** `uv run pytest tests/phases/design/test_checks.py -q`

**Dependencies:** Task 2 (Task 3 for `hand-edited-view`) · **Files:**
`src/aise/phases/design/checks.py`, `tests/phases/design/test_checks.py` · **Scope:** M

---

## Checkpoint A: after Tasks 1–4
- [x] AC 3, 4 (render/trace), 5 and 9 covered; all tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding

---

## Task 5: Pipeline draft

**Description:** `agent.py`: `DesignAgent.draft` reads the approved requirements, runs the four
stage agents (prompts `design/{usecases,domain,behaviour,architecture}.md`), each with the
requirements and the earlier stages' output; merges (operations the behaviour stage needs are
added to their classes), assigns IDs, renders, saves `design.json` + views in one commit.

**Acceptance criteria:**
- [x] AC 1: scripted stages → one commit with `design.json` and all views; summary counts use cases, classes, sequences, components, decisions
- [x] AC 2: use cases list requirement IDs; `UC-n` assigned by code
- [x] Each stage's task contains the requirements and the earlier stages' output

**Verification:** `uv run pytest tests/phases/design/test_agent_draft.py -q`

**Dependencies:** Tasks 1–3 · **Files:** `src/aise/phases/design/agent.py`,
`src/aise/prompts/design/{usecases,domain,behaviour,architecture}.md`,
`tests/phases/design/{conftest,test_agent_draft}.py` · **Scope:** M

---

## Task 6: Review round

**Description:** After merging: `check` + critic (`design/critic.md`); findings grouped by stage;
the earliest affected stage and every later stage are regenerated once with their findings;
re-check; remaining findings in the summary.

**Acceptance criteria:**
- [x] AC 6: an `unknown-operation` finding regenerates behaviour (and architecture) but not use cases/domain; the saved model is the improved one
- [x] Clean model → no regeneration (call count)
- [x] Remaining findings are listed with rule and element

**Verification:** `uv run pytest tests/phases/design/test_agent_review.py -q`

**Dependencies:** Tasks 4, 5 · **Files:** `src/aise/phases/design/agent.py`,
`src/aise/prompts/design/critic.md`, `tests/phases/design/test_agent_review.py` · **Scope:** M

---

## Task 7: Revise and discuss

**Description:** `revise`: the stages get the current model and the instruction; names and IDs
of unchanged elements stay (`assign_design_ids` with the previous model). `discuss`
(`design/discuss.md`): answers from the decision log, model and requirements; no commit.

**Acceptance criteria:**
- [x] AC 8: revising keeps `UC-n`/`D-n` and class names of unchanged elements
- [x] AC 7: decisions have `D-n` and elements; `discuss` receives the decision log and changes nothing
- [x] Model failures propagate (workflow shows `last_error`)

**Verification:** `uv run pytest tests/phases/design/test_agent_revise.py -q`

**Dependencies:** Task 6 · **Files:** `src/aise/phases/design/agent.py`,
`src/aise/prompts/design/discuss.md`, `tests/phases/design/test_agent_revise.py` · **Scope:** M

---

## Checkpoint B: after Tasks 5–7
- [x] AC 1, 2, 6, 7, 8 covered (ScriptedLLM)
- [ ] Review with human before proceeding

---

## Task 8: Workflow, trace and web integration

**Description:** Through the workflow: approved requirements → design phase in review; trace
index reaches use cases, classes and sequences. Web: `agents.py` uses `DesignAgent`; the
Diagrams tab lists decisions (title, decision, alternatives, elements as trace links); banner
lists code, tests, deployment as stand-ins.

**Acceptance criteria:**
- [x] AC 9–10: workflow integration test; Diagrams tab shows decisions; banner updated
- [x] HTTP story: requirements approved → design started (scripted) → five views listed → approve
- [x] Decision text is escaped

**Verification:** `uv run pytest tests/phases/design tests/web -q`

**Dependencies:** Task 7 · **Files:** `src/aise/web/{agents.py,routes/files.py}`,
`src/aise/web/templates/partials/diagrams.html`, `tests/phases/design/test_integration.py`,
`tests/web/test_design_story.py` · **Scope:** M

---

## Task 9: Live eval

**Description:** Eval on the three showcase requirement sets (fixtures written from the P1 eval
runs, so the design eval does not depend on P1's model calls): run `draft`, record classes, use
cases, sequences, decisions, findings after review, calls, time → `docs/eval/design-<date>-<model>.md`.
Ask before running (free-tier quota).

**Acceptance criteria:**
- [x] AC 11: no error findings after review for the three cases (or documented failures) — 3/3, docs/eval/design-2026-11-03-gemini-gemini-3-flash-preview.md
- [x] Report written before asserting; `AISE_EVAL_CASES` filter works
- [x] Coverage of `src/aise/phases/design/` ≥ 90 % in the default run (99 %)

**Verification:** `uv run pytest -m live tests/phases/design/test_eval.py -q`

**Dependencies:** Tasks 5–7 · **Files:** `tests/phases/design/eval/{__init__,cases}.py`,
`tests/phases/design/test_eval.py`, `docs/eval/` · **Scope:** M

---

## Checkpoint C: module complete
- [x] All 11 acceptance criteria covered
- [x] Coverage `src/aise/phases/design/` ≥ 90 %
- [x] CAPABILITY-MAP updated; `design-refinement` spec written
- [ ] Human review
