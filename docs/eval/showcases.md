# Showcases: how aise behaved on small, medium and larger projects

All five showcases reached the same end state: P1–P7 approved, one maintenance change taken
through every phase and closed, all generated tests green, and the Docker deployment verified
(build, start, probes, restart, volume). Model for all of them: DeepSeek V4.1 Flash via
OpenRouter (the course budget). The artefacts and git history are in [showcases/](../../showcases/).

## Size of what aise produced

| | tictactoe | notes | expenses | habit-tracker | group-chat |
|---|---|---|---|---|---|
| Size class | small | small | medium | medium | larger |
| Requirements (REQ/NFR/CON) | 16 | 8 | 12 | 13 | 17 |
| Use cases | 7 | 5 | 3 | 6 | 8 |
| Diagram files | 12 | 10 | 8 | 11 | 13 |
| Source files / non-blank lines | 12 / 614 | 11 / 425 | 6 / 522 | 8 / 626 | 17 / 1 278 |
| Classes | 8 | 4 | 9 | 7 | 11 |
| Generated tests | 61 | 36 | 48 | 44 | 65 |
| Workspace commits | 320 | 68 | 234 | 210 | 215 |
| Stresses | game state, persistence added in P7 | tags, filter, SQLite | several components, DB, aggregation | date logic (streaks), DB volume | real-time (SSE), external API, multiple users |

Commit counts include every agent step, proposal and approval; the walkthroughs (tictactoe,
expenses, habit-tracker) were developed by hand in the UI over several days and aise was fixed
in between, which is why they have more commits than the unattended runs.

## How the runs went

**Small (notes, unattended).** Six runs with the scripted driver
([tools/e2e_run.py](../../tools/e2e_run.py)) that clicks the Next step card like a developer
would. The first five stopped (tests twice, design, a missing action, deployment); each stop
was a defect in aise and was fixed with a failing test first. The sixth run completed P1–P7 in
**27 minutes with one red card**.

**Medium (expenses, habit-tracker, by hand).** Both completed, but only after 18 and 28 aise
fixes. Almost every stop in P4 came from checks that were stricter than necessary
(an entry point may import what it wires up, a constructor step is satisfied by `Class(...)`,
`except X: pass` is not a placeholder). This led to the main design change of the project:
P4 now blocks only what is provably broken or unsafe; design conformance and traceability are
shown as warnings and repaired in one click ([architecture §3a](../architecture.md)). The tests,
in contrast, found real defects every time (a read-only `Habit.id` that was assigned, a missing
`db_path`).

**Larger (group-chat, unattended).** Three attempts. The first two stopped in the tests. The
third reached an approved deployment in one session (requirements 2 min, design 10 min with
two automatic repair rounds, code 9 min, tests 44 min including a 14-minute provider outage and
five diagnosis rounds that sent fixes back to the code). The maintenance change then needed
three resumes in P7, because the larger project hit limits that never showed on the small ones:

| Found | Fixed in aise |
|---|---|
| a test left a thread blocked, the whole suite ran into its time-out | hard exit once the reports are written; 60 s limit per test |
| writers guessed enum names of modules they could not see | writers see the public surface of every product module |
| one weakened assertion threw away the whole test revision | only the weakened tests are restored (with their imports) |
| the Next step card missed one wording of a failed pre-check | every failed pre-check offers *Discard* |
| failures caused by an earlier change blocked an unrelated fix | they are re-run once without the revision and tolerated if they fail there too |

End state: 65/65 tests, deployment re-verified in Docker, CHG-1 *A member can leave a group*
closed.

## What scaled and what did not

- **Requirements and design scale well.** P1 took 1–2 minutes on every project; P2 grew from
  2 minutes (notes) to 10 (group-chat) with the number of sequence diagrams, and stops stayed
  rare (two automatic repair rounds on the larger project). The clarifying questions were relevant every time (storage, languages, real-time).
- **Code generation scales, its checks did not.** Strict design-conformance checks stopped the
  medium projects more often than any real defect; turning them into advice fixed that.
- **Tests are where size hurts.** P5 grows from 6 minutes (notes) to 44 minutes
  (group-chat): more test files, every run in Docker, and every failure diagnosed by a model.
  Most red cards on the larger project were in P5 and P7's test step.
- **What stays untested.** The external translation API is never called during verification
  (the sandbox has no internet); it is configured, and the app shows the original text when the
  provider is unavailable, but the real translation is not proven.
- **Green tests are not the requirement.** In tictactoe the design kept the score in the browser,
  the code kept it in server memory, and 41 green tests agreed with each other; only using the
  app showed that the score was lost on restart. That became the P7 change.
