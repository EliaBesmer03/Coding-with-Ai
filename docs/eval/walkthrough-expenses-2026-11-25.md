# Walkthrough "Expenses" (P1–P7): Feedback

**Project:** Web app for expenses with amount, category and date. It shows a list and the total per category and month; the data survives restarts (SQLite).
**Maintenance change (P7):** "Expenses can be marked as recurring every month."
**Period:** 24–25 Nov 2026 · Model: `openrouter/deepseek/deepseek-v4.1-flash-1017`
**Result:** All phases are approved, CHG-1 is closed (`done`). The app runs with Docker Compose.
**aise fixes:** 18 commits on branch `walkthrough-expenses`, each preceded by a failing test. At the end all checks passed (pytest 1429 passed, ruff, mypy). The branch is not yet merged into `main`.

Procedure as agreed: on every failure and every "needs input" I read `.aise/workflow.json`, `.aise/conversations/<phase>.jsonl` and `design/design.json`. I then assigned the cause to one of three groups: artefact, design, or a bug in aise.

---

## Results per phase

### P1 Requirements: does aise ask real clarifying questions?
**Yes.** aise asked one blocking question, about storage. Further open points were listed as "Open questions" in the document and answered later.

- 🐞 Chat answers to open questions in the *document* were rejected ("nothing to answer") while the phase was `in_review`. → `82aee04`
- 🐞 After a change the open tab did not reload; you had to click the tab again. → `4e46829`
- 🐞 Safari loaded old versions of `app.js`/`app.css` from its cache, even Cmd+Shift+R did not help. These files now carry a content hash. → `995bfce`

### P2 Design: DB component, container node, every component assigned to a node?
**Yes**, all three points are met. However, there was a cycle Core ↔ Storage that P2 let through. Only P4 rejected it. Fixed via a proposal with a new component `DomainModel`.

- 🐞 Component cycles are now reported as errors already in P2. → `7cfa2d3`

### P3 Design change as a proposal
**Works.** The planned change, a class Category, already existed. I therefore used "optional note" instead.

- 🐞 Clicking a diagram element did not open a comment field. Mermaid prefixes element IDs with `mermaid-<n>-`, which aise did not recognise. → `0d26318`

### P4 Code: does it pass on the first attempt?
**No, only on the third attempt** (the first one aborted after about 9.5 min). Both aborts came from overly strict checks in aise, not from bad code:

- 🐞 `component-import`: the entry point (composition root) was not allowed to import components it only reaches indirectly. → `62b718d`
- 🐞 `sequence-call`: calls to classes that are only reachable indirectly were treated as errors. → `0f82ded`

### P5 Tests: does the system test find real defects? How long does it take?
**Yes, real defects were found.** About **18.5 min** to the first result. Found:
- missing `db_path`
- `Expense.id` frozen, although the ID is only created on save
- `category.key` without `()`
- a bug in `money.amount`

There were also several test bugs, which were corrected through revisions. At the end 34/34 were green.

- 🐞 A test module that could not be imported stopped the whole run. → `e2e46f0` (`--continue-on-collection-errors`)
- 🐞 On collection errors the diagnosis received no traceback. → `7346f6a`
- 🐞 After an accepted code fix, a test revision was rejected as "stale" and the preview said "This option no longer applies". → `6b02137`, `9dd5f1f`
- 🐞 The source snapshot contained `__pycache__`/`.pyc`, which caused a UnicodeDecodeError. → `3e9082e`
- ⚠️ My own mistake: I had suggested a "lazy" DB initialisation. The code agent rightly rejected it because it contradicts D-12. It was solved with an import inside the test fixture.

### P6 Deployment: Compose with readiness, probes, restart, SQLite on the volume? Does `docker compose up` run locally?
**Yes.** About **5 min**, all stages green. In addition I checked by hand that the data persists: POST, then restart, then `down`/`up` on the volume. A preview also ran locally on port 8001. TLS was accepted as a deviation (HTTP only).

- 🐞 P6 asked where the DB is written. It did not recognise the environment variable's name because the code reads it through a module constant (`os.environ.get(_DB_PATH_ENV, …)`). → `a31f25a`
- ⚠️ Open warnings:
  - The restart probe is shallow.
  - There is no POST probe.
  - The `.env` from the README is not wired up.

### P7 Maintenance: "recurring every month"
**Works, but was tedious.** aise correctly classified the change as `additive / minor` and asked four sensible clarifying questions:
- How is it computed? → projected only, no copies
- Can it be stopped? → no, because of CON-3
- When is the flag set? → only on entry
- Which day of the month counts? → answer: every later month, regardless of the day

Flow:
- **Requirements:** REQ-9 new, REQ-1/4/5/6/7 and CON-3 adjusted. One revision had deleted a rule from REQ-2 (reject 12.345); a second revise restored it.
- **Design:** new decision D-22: `recurring` is a column, `find_by_month` projects.
- **Code:** migration of the existing DB via `ALTER TABLE`.
- **Tests:** 4 attempts, see below. Result 48/48 green; the new cases are covered:
  - counts in its own month and in later months, not in earlier ones
  - appears only once in the list
  - flag survives a restart
  - no edit/delete/stop
- **Deployment:** only the trace header changed (D-22), deterministically and without a model. Verified by hand:
  - The old volume is migrated on start; the old expense keeps `recurring = 0`.
  - The new recurring expense counts from its month onwards.

Bugs in aise found in P7:
- 🐞 The maintenance tab did not show the result of background actions (banner, but no reload). → `cbcdcd0`
- 🐞 A decision was not allowed to name a requirement ID in `elements` ("REQ-6 does not exist"). The design agent then removed correct references. → `3772145`
- 🐞 A test plan with scenarios *and* side questions was discarded as invalid (StructuredOutputError). → `aa1b460`
- 🐞 The P6 report stores the probes' responses, i.e. HTML with `<!-- @trace … -->`, cut off mid-line. P5 read these as broken trace tags and asked 6 questions nobody could resolve. → `5165735`
- 🐞 The `shared-state` finding did not name the variable. The repair agent therefore left `_VOID_TAGS = {...}` in place. The finding now names variable and line and suggests `frozenset`/`tuple`, both of which are also allowed. → `5165735`
- 🐞 On a collection error (node ID `file::module`) the diagnosis received neither the test file nor the code. It then classified a test bug as "environment". → `0beac70`

---

## Open points (not fixed)

1. **Fallback model has no effect.** `gpt-6.2-sol` is listed in `config/models.toml` as a fallback, but the guardrail in the OpenRouter workspace blocks it ("Model blocked by guardrail"). When DeepSeek hung, the test writer therefore failed completely. Either the workspace admin enables the model, or it is removed from the list.
2. **Hanging model calls take very long.** With `timeout_s = 1200` and `retries_per_model = 2`, a single agent call blocked for almost 2 hours. Meanwhile the UI only shows "model_call". Suggestion: a shorter timeout for writing tasks, and show in the UI how long the call has been running.
3. **Test proposals are shown untested.** Only on accept does it turn out they are red ("selected test revision run did not pass"). Then the whole proposal has to be discarded. After the discard the editor starts again from the old file, so a partial repair is lost. Suggestion: run the proposal before showing it and include the result.
4. **Continue in P7.** A step counts as "done" even if the phase only ended with questions or an error. Continue then waits for an approve that can never come. The step has to be restarted from the phase's tab. That works, but is not obvious.
5. **Recurring test bug.** `expenses.web` builds the app and the SQLite file in the current folder on import (D-12). The test agent twice moved the import back to the top of the module, and in the sandbox the current folder is not writable. A note in the test writer's prompt about import side effects would help here.
6. **P6 does not check migration.** The probes test an empty DB. I verified by hand that an existing volume is migrated after a schema change. A probe with "old DB from the previous deployment" would cover this.
7. **Minor points:**
   - A requirements revision silently deleted an existing rule (REQ-2).
   - Code warnings (`boundary-validation`: Money constructor, type of the `recurring` flag) were shown but did not block anything.

## Summary

| Phase | Criterion met? | Attempts / duration | aise fixes |
|---|---|---|---|
| P1 | ✅ real clarifying questions | 1 | 3 |
| P2 | ✅ DB and container, everything assigned (cycle found only later) | 1 + proposal | 1 |
| P3 | ✅ proposal | 1 | 1 |
| P4 | ❌ not on the first attempt | 3 (≈ 9.5 min per run) | 2 |
| P5 | ✅ real defects | ≈ 18.5 min + revisions | 5 |
| P6 | ✅ Compose, probes, volume, runs locally | ≈ 5 min | 1 |
| P7 | ✅ CHG-1 `done`, migration works | tests: 4 attempts | 5 |

Conclusion: in the end aise delivers a usable result in every phase. Most obstacles came from overly strict or imprecise checks in aise itself, not from bad artefacts. Without interventions in aise the run would have got stuck several times: in P4, P5 and in the test step of P7. The fixes are on `walkthrough-expenses` and should be merged into `main` before the next run.
