# Walkthrough "Habit Tracker" (P1–P7): Feedback

**Project:** Web app for habits with daily check-off, current and longest streak. The data survives restarts (SQLite on a Docker volume).
**Maintenance change (P7):** an automatic **weekly joker**. Per calendar week (starting Monday) the first missed day does not break the streak; a second one does.
**Period:** 25–28 Nov 2026 · Model: `openrouter/deepseek/deepseek-v4.1-flash-1017`
**Result:** All phases are approved, CHG-1 is closed (`done`). 44/44 tests are green, and the app runs with Docker Compose.
**aise fixes:** 28 commits on branch `walkthrough-habits`, each preceded by a failing test. At the end all checks passed (pytest 1506 passed, ruff, mypy). The branch is now merged into `main`.

First run through with the **new interface** (overview, pipeline bar, one "Next step" card per phase, one conversation per phase). Same procedure as for Expenses: on every failure I read `.aise/workflow.json`, the conversations and `design/design.json`, and classified the cause as an artefact, design or aise bug.

---

## Results per phase

### P1 Requirements
**Works.** 13 requirements were produced without an abort. The problems were all in the new interface:

- 🐞 "another operation is still running" appeared in the bottom right during a run. → `3a51bba`
- 🐞 After a run ended the page did not refresh, and the clock in the chat kept running. → `5451044`, `d396789`
- 🐞 Of several triggered refreshes only the last one arrived (htmx queue without `source`). → `768257f`

### P2/P3 Design
**Only after correction.** The first draft had a component cycle and called an operation that did not exist. The repair in aise had only one round, and approve was possible despite errors.

- 🐞 There is now a second, targeted repair round. Approve is locked while check errors are open, and "Let aise fix them" fixes them in one click. → `930eca3`
- Prompt additions: no cycles, a domain component for shared entities, and an ID that is only created on save is returned from `add()`. → `6f4d1c4`

### P4 Code: does it pass on the first attempt?
**No.** There were several aborts, one of them after about 9 minutes. Almost all came from **overly strict checks in aise**:

- 🐞 A resource was not allowed to serve a class implemented by a Python file. → `523bfb2`
- 🐞 Requirement IDs as evidence for a dependency were rejected. → `0db008a`
- 🐞 Missing interaction trace IDs caused an abort. aise now adds them deterministically. → `d8abde0`
- 🐞 `except X: pass` was treated as a placeholder. → `21bcc82`
- 🐞 A constructor step in the sequence diagram was not satisfied by `Class(...)`. → `a9b0fa3`
- 🐞 All or nothing: with one remaining error the whole code was lost. It is now kept, and the errors are fixed in a targeted way. → `bc11946`

### P5 Tests: does the system test find real defects?
**Yes, three real product bugs** that P4 had let through:
- `Habit.id` was read-only but was assigned.
- The arguments of `HabitService` were swapped.
- There was no FastAPI app with routes (`controller.app`).

A run took up to **25 minutes**. aise bugs fixed:
- 🐞 Constant test values such as `ZoneInfo(...)` and `re.compile(..., re.IGNORECASE)` were treated as module side effects. → `a4755ba`, `0495da7`
- 🐞 The test image lacked `httpx`, which the FastAPI TestClient needs. → `3a93557`
- 🐞 The pseudo-question "Review the persisted run evidence" was shown like a real question with "Answer". As a result a code fix went to the tests instead of the code. → `3a93557`
- 🐞 The model listed the affected tests of a revision itself, and that went wrong three times. aise now computes them. → `8471c50`
- 🐞 A red pre-check had to be re-described by hand. There is now an automatic correction. → `75e9f29`
- 🐞 A phase interrupted by a server stop stayed on "working". → `a6da980`

### Root cause analysis: why so many bugs?
After the pile-up I dug deeper and found five structural causes:

1. P4 had **no type or execution check**. The three product bugs therefore only surfaced in P5, each after a long run. mypy finds all three in under a second.
2. **The LLM reviewer's opinions drove changes.** A false "identifier-not-propagated" finding made the editor rewrite `repository.py` and brought the `habit.id` bug back.
3. **Overfitted checks** stopped entire phases (see P4).
4. **Contradictions in the design** (cycle, missing operation) made it into the code.
5. **Too much context** for a fast model with little reasoning.

This led to measures A–E:
- **A:** mypy in P4. What crashes at runtime blocks; the rest is a warning. → `f94f664`
- **B:** reviewer findings are only hints now, and a repair stays limited to the changed files. → `5f4b4a4`
- **C:** model parameters per role: the writers of code and tests think with `reasoning_effort = medium`. → `9d55420`
- **D:** removed duplicate context from the revision requests. → `ca3268a`
- **E:** prompts: tests check behaviour, design contracts stay consistent. → `6f4d1c4`

### P6 Deployment
**Yes**, and P6 found a real bug: the database was hard-wired to `habits.db` instead of living on the volume. P6 asked, and the solution was `HABITS_DB_PATH`. Verified by hand: create a habit, check it off, restart, `down`/`up`, and the data is still in `/data/habits.db`. The preview ran locally on port 8002.

### P7 Maintenance: weekly joker
**Works. But the flow revealed four gaps in aise, which I fixed right away:**

- **Requirements:** REQ-5/REQ-6 adjusted (joker, week starts Monday, applies retroactively, is not stored).
- **Design:** new decision D-31.
- 🐞 **Code:** the code agent correctly answered "the approved design must change first", because `longest_streak()` had no `today` parameter. But the card offered **Approve**, and the step counted as done without any code having changed. The card now shows "The design must change first", and **"Ask the design to change"** sends the reasoning to the design in one click. The later "Update the code" repeats the deferred request. → `cfd76cb`
- **Tests:** a missing joker in `current_streak` was fixed via "Send to code".
- 🐞 **Tests:** the newly generated suite called `HabitRepository()` in a helper function without the required path, so 10 tests failed already during setup.
  - **New:** generated tests are checked with mypy against the product code. In a draft the error goes to the repair, in a revision to the automatic correction, without a test run. → `80ed3d0`
  - The new check also found an attribute `task.done` in aise's own test data that does not exist.
- 🐞 **Tests:** the diagnosis named the test bug including the fix, yet you still had to type it out. There is now **"Let aise fix the tests"**, and one click corrected all 10 in a single pass. → `28cd996`
- **Deployment:** regenerated; aise's run passed. Checked in the newly built container:
  - Mon, Tue, *Wed missed*, Thu, Fri: streak 5
  - Mon, *Tue and Wed missed*, Thu: streak 1
- 🐞 **Closing:** the change report called code, tests and deployment "unaffected: still approved", although 42 files were changed. Reason: these phases had been updated via the buttons on their own pages and were already approved at "Continue". Continue now records the phase's commits since the change started. → `29acb80`
  - The report of CHG-1 was **deliberately left unchanged**, as evidence of the bug.

---

## Open points (not fixed)

- **P5 runtime:** a full run with diagnosis takes 10–25 minutes. The new type checks save runs but do not speed up the run itself.
- **Warnings in P4/P6:** about 20 warnings remain open, for example `os.environ` instead of `dict` or a shallow restart probe. They deliberately do not block.
- **Joker in the UI:** the app does not show that a joker was used. That is intended by the requirement; you only see it in a streak that does not break.
- **Handling of changes:** updating a phase via its own page instead of Maintenance → Continue bypasses P7's step guidance. The report is now correct, but the interface could point more strongly to Continue.

## Summary

The Habit Tracker went through all seven phases, and the tests found four real product bugs (three in P5, one in P6). Most stops, however, came from aise itself: overly strict checks and missing deterministic checks. The key insight is that **deterministic checks (mypy) belong before the LLM's judgement**. Since A–E and the type check of the tests, aise fixes such bugs before a long run starts. Where the diagnosis already knows what to do (design first, test bug, check error), one click now replaces typing.
