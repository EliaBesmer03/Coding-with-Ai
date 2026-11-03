# Tasks: requirements (P1)

Plan: [plan.md](plan.md) · Spec: [SPEC-requirements.md](../../../SPEC-requirements.md)
Every task also clears the project-wide bar: tests pass, `ruff` and `mypy --strict` clean (gates
and commit in **one** chained command; task-list updates as a separate step), no unrelated
changes. Default tests use `ScriptedLLM`; live tests only with `-m live`.

---

## Task 1: Models and deterministic checks

**Description:** `phases/requirements/models.py` (`Question`, `Analysis`, `RequirementDraft`
with `existing_id`, `Draft`, `Finding`, `Review`) and `checks.py`: `check(doc, sources) ->
list[Finding]` with the rules `vague-term` (EN/DE lists; allowed when the sentence has a number
with unit or a comparison), `missing-acceptance`, `untestable-acceptance`, `unknown-source`
(whitespace/case-insensitive substring of description + answers), `duplicate`.

**Acceptance criteria:**
- [x] Each rule flags a crafted English and a crafted German example and passes a clean one
- [x] "responds in under 200 ms" / "in weniger als 2 Sekunden" are not vague; "fast" / "schnell" alone are
- [x] Findings carry rule, requirement id, message and severity

**Verification:** `uv run pytest tests/phases/requirements/test_checks.py -q`

**Dependencies:** None · **Files:** `src/aise/phases/__init__.py`,
`src/aise/phases/requirements/{__init__,models,checks}.py`, `tests/phases/requirements/test_checks.py`
· **Scope:** M

---

## Task 2: ID policy

**Description:** `ids.py`: `highest_used(workspace) -> dict[prefix, int]` from the current
`requirements.md` and every version in its history; `assign_ids(draft, previous, highest) ->
RequirementsDoc`: keep valid existing IDs, number new ones above the highest ever used per prefix
(REQ/NFR/CON by type), treat unknown existing IDs as new, keep order.

**Acceptance criteria:**
- [x] Existing IDs stay; new ones continue above the highest ever used (also after deletions)
- [x] An invented `existing_id` ("REQ-99" not in the document) gets a fresh ID
- [x] Type decides the prefix (functional → REQ, non-functional → NFR, constraint → CON)

**Verification:** `uv run pytest tests/phases/requirements/test_ids.py -q`

**Dependencies:** None · **Files:** `src/aise/phases/requirements/ids.py`,
`tests/phases/requirements/test_ids.py` · **Scope:** S

---

## Checkpoint A: after Tasks 1–2
- [x] AC 5 and 7 (pure part) covered; all tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 3: Blocking questions and first draft

**Description:** `agent.py`: `RequirementsAgent.draft` runs the analyst (`run_structured` →
`Analysis`); blocking questions and fewer than `max_question_rounds` rounds asked so far →
`PhaseOutcome(questions, summary)` without a commit (round marker in the summary); otherwise the
writer (`Draft`) → `assign_ids` → `save_requirements`. `revise` without an existing document
continues this flow using the instruction (answers). Prompts `requirements/analyst.md`,
`requirements/writer.md`.

**Acceptance criteria:**
- [x] AC 1: vague description (scripted analyst with questions) → outcome with questions and no commit; through the workflow the phase is `needs_input`
- [x] AC 2–3: answers via `revise` → requirements committed; after two rounds the writer runs even if the analyst still asks, and those questions become open questions
- [x] AC 4: no blocking questions → draft committed with IDs from `assign_ids`; the writer received description and answers

**Verification:** `uv run pytest tests/phases/requirements/test_agent_draft.py -q`

**Dependencies:** Tasks 1, 2 · **Files:** `src/aise/phases/requirements/agent.py`,
`src/aise/prompts/requirements/{analyst,writer}.md`, `tests/phases/requirements/test_agent_draft.py`
· **Scope:** M

---

## Task 4: Review round

**Description:** After the first draft (and every revision): run `check` and the critic
(`Review`); if anything is reported, call the writer once more with the findings, re-check, save,
and list remaining findings in the outcome summary. Prompt `requirements/critic.md`.

**Acceptance criteria:**
- [x] AC 6: a draft with a vague term → critic + check findings reach the writer's second call; the saved document is the improved one
- [x] Clean first draft → no second writer call
- [x] Findings left after the round appear in the summary (rule + requirement id)

**Verification:** `uv run pytest tests/phases/requirements/test_agent_review.py -q`

**Dependencies:** Task 3 · **Files:** `src/aise/phases/requirements/agent.py`,
`src/aise/prompts/requirements/critic.md`, `tests/phases/requirements/test_agent_review.py` · **Scope:** M

---

## Task 5: Revise, discuss, failures

**Description:** `revise` with an existing document: writer gets the current document (with IDs)
and the instruction → review round → `assign_ids` against the previous document → save.
`discuss`: an agent (`requirements/discuss.md`) answers using the current document; nothing is
saved. Model failures propagate.

**Acceptance criteria:**
- [x] AC 7 (integration): revising keeps IDs of unchanged requirements and numbers new ones
- [x] AC 8: `discuss` returns the model's answer and creates no commit
- [x] AC 9: `ModelUnavailableError` from any of the three agents propagates; through the workflow the phase shows `last_error`

**Verification:** `uv run pytest tests/phases/requirements/test_agent_revise.py -q`

**Dependencies:** Task 4 · **Files:** `src/aise/phases/requirements/agent.py`,
`src/aise/prompts/requirements/discuss.md`, `tests/phases/requirements/test_agent_revise.py` · **Scope:** M

---

## Checkpoint B: after Tasks 3–5
- [x] AC 1–9 covered by tests (ScriptedLLM)
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 6: Web wiring and HTTP story

**Description:** `aise/web/agents.py` uses `RequirementsAgent` for the requirements phase unless
`--stand-in`; the banner lists the phases that still use stand-ins. HTTP test: create → start
requirements (questions) → answer via chat (`answer_questions`) or revise → draft → approve, all
with `ScriptedLLM` driving orchestrator and requirements agents.

**Acceptance criteria:**
- [x] AC 10: without `--stand-in` the requirements phase uses the real agent; the banner names the stand-in phases
- [x] The HTTP story reaches an approved requirements phase whose document came from the writer
- [x] With `--stand-in` everything stays stand-in (fast demo without models)

**Verification:** `uv run pytest tests/web -q`

**Dependencies:** Task 5 · **Files:** `src/aise/web/{agents,projects,app}.py`,
`src/aise/web/templates/base.html`, `tests/web/test_requirements_story.py` · **Scope:** M

---

## Task 7: Eval set and live report

**Description:** `tests/phases/requirements/eval/cases.py` (~6 cases: vague todo, clear todo
CLI, library management, booking-style ambiguity, real-time group chat with translation API,
German description) with expectations; `test_eval.py` (`-m live`) runs each case through the
agent (answering questions with scripted answers from the case), asserts hard expectations and
writes `docs/eval/requirements-<date>-<model>.md`. Run once against the local model (ask first:
long run).

**Acceptance criteria:**
- [ ] AC 11: vague cases ask blocking questions, clear cases do not; no invented sources — first run 2026-10-15: 4/6 cases clean (0 invented sources, 0 findings after review); vague-todo and todo-de failed on Gemini overload (503) / free quota (429); rerun with AISE_EVAL_CASES
- [x] Report lists per case: questions asked (expected?), number of requirements, findings after review, invented sources, duration (`docs/eval/requirements-2026-10-15-gemini-gemini-3-flash-preview.md`)
- [x] Coverage of `src/aise/phases/requirements/` ≥ 90 % in the default run (100 %)

**Verification:** `uv run pytest -m live tests/phases/requirements -q`; report file exists

**Dependencies:** Tasks 3–5 · **Files:** `tests/phases/requirements/eval/{__init__,cases}.py`,
`tests/phases/requirements/test_eval.py`, `docs/eval/` · **Scope:** M

---

## Checkpoint C: module complete
- [x] AC 1–10 covered by tests
- [ ] AC 11: full green eval run (2 cases pending, see Task 7)
- [x] Coverage `src/aise/phases/requirements/` ≥ 90 % (100 %)
- [x] CAPABILITY-MAP updated
- [x] `design` spec written
- [ ] Human review (incl. checkpoints A and B, collected during /build auto)
