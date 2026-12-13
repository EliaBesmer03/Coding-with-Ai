# Plan: restructuring the aise UI

As of: 25 Nov 2026 · Status: **stages 0–7 implemented** (branch `ui-redesign`), stage 8 open
Goal: aise should feel like *one* coherent piece of software. You should always see **where you are, what to do next and where to type.**

---

## 1. Starting point: what is hard today

These points come directly from the "Expenses" walkthrough (`docs/eval/walkthrough-expenses-2026-11-25.md`).

**Inputs are scattered.** There are 6 different places where you type:

| Where | What for | Problem |
|---|---|---|
| Chat on the right, with "Focus" selector | ask, change, answer questions | You do not know whether the message *changes* something or only asks. The phase has to be picked in a dropdown. |
| Rail on the left, field "What should change?" per phase | request a revision | very small, not next to the artefact, no feedback on where the result appears |
| Diagram, click an element, then comment field | ask or change about one element | hard to find, did not work until the fix |
| Maintenance tab, field "New change" and field "Your answers" | change request and answers | own logic, separate from the chat |
| Tests tab, "Send to code" | hand a diagnosis to the code phase | unclear when you need this instead of a test revision |
| File editor ("edit source") | write directly | afterwards "Sync hand edits" is needed, otherwise aise does not notice |

**The next step is not visible.** Questions during the walkthrough were, for example:
- "Where do I type this?"
- "Don't I have to Send to code?"
- "What do I have to do now?"
- "I can't press Continue."

Status is shown in several places: badge in the rail, "proposal pending: show", open questions in the rail, diagnoses in the tab, toast errors. Nowhere is there *one* statement of what to do now.

**Tabs do not match the phases.** There is "Code, tests & deployment" *and* "Tests" *and* "Deploy". Design refinement (P3) has no place of its own. Maintenance is a tab that works across all phases.

**Long runs stay silent.** P5 takes about 18 min, a hanging model up to 2 hours. You only see "model_call" in the activity log, without duration or progress.

**Errors are technical.** One example is `GateError: selected test revision run did not pass (failed)` as a toast. There is no explanation of what happened and what to do now.

**In maintenance mode you lose track.** A change runs through 5 phases. Where it currently stands is only visible in the maintenance tab. "Continue" sometimes waits for something that never comes.

---

## 2. Guiding principles

1. **One phase, one screen.** Each phase has its own page with three parts: status at the top, artefact in the middle, conversation on the right.
2. **Always exactly one "next step".** At the top is a card with plain text and *one* main button, for example "aise has 2 questions. Answer them below." or "Proposal ready. Review and accept."
3. **One input field per phase.** You always type in the same place. What the message does is chosen visibly: *Ask*, *Change* or *Answer*. Afterwards the conversation states what happened.
4. **Writing directly is equal.** Every artefact has "Edit". Saving counts as your own change and is detected automatically. A "Sync hand edits" button is no longer needed.
5. **Feedback appears where you asked.** Answers, proposals with diff, test runs and errors appear as cards in the phase's conversation, in chronological order.
6. **A change is a visible mode.** When a change is open, a banner shows all its steps. The current step leads directly into the right phase.
7. **Errors in plain language, with a way out.** Every error says what happened, whether you need to do something, and offers a button such as "Retry" or "Discard proposal".

---

## 3. New layout

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ aise · Expenses                         CHG-1 open: step 4/5 (Tests) ▸       │  Header + change banner
├───────────┬──────────────────────────────────────────┬───────────────────────┤
│ ① Reqs   ✓│  NEXT STEP                               │  Conversation · Tests │
│ ② Design ✓│  ┌────────────────────────────────────┐  │                       │
│ ③ Code   ✓│  │ 3 tests are red. aise says: test    │  │  you: Add tests for   │
│ ④ Tests  ●│  │ bug, not a code bug.                │  │  REQ-9 …              │
│ ⑤ Deploy ○│  │ [Request fix]  Details ▾            │  │                       │
│ ───────── │  └────────────────────────────────────┘  │  aise · proposal      │
│ Maint.    │                                          │  ┌─────────────────┐  │
│ History   │  ARTEFACT  [Plan] [Runs] [Files]         │  │ 2 files    Diff │  │
│           │  … test plan, runs, diagnoses …          │  │ [Accept][Discard]│ │
│           │                                          │  └─────────────────┘  │
│           │                                          │  ⏳ test-writer 3:12   │
│           │                                          │  ┌─────────────────┐  │
│           │                                          │  │ (Ask|Change)    │  │
│           │                                          │  │ …               │  │
│           │                                          │  └─────────────────┘  │
└───────────┴──────────────────────────────────────────┴───────────────────────┘
```

- **Left: pipeline as a stepper.** The phases appear in order, each with a symbol: ✓ approved, ● active/to review, ? questions open, ⟳ running, ⚠ stale, ○ not started. A click opens the phase. Below follow Maintenance and History.
  - Design refinement (P3) is not a separate step but the revision loop *within* the design phase. This matches the assignment.
- **Middle top: "Next step".** A card computed from the state (see section 5). It contains one main button and optional details.
- **Middle: the phase's artefact**, with sub-views instead of global tabs:
  - Requirements: cards · source
  - Design: diagrams · decisions · source
  - Code: file tree + editor · deviation from the design
  - Tests: plan · runs · diagnoses · strength
  - Deployment: files · verification · run it yourself
- **Right: the phase's conversation.** It shows this phase's conversation, the cards for proposals and runs, the progress indicator and the input field.
  - An additional "Project" thread is meant for questions across phases, for example "Why is there D-12?".
- **Trace drawer.** Clicking `REQ-9`, `D-22`, `class:Expense` or a code line with `@trace` opens a drawer on the right. It shows the chain requirement → diagram → code → test. Every link is clickable and jumps into the right phase (C5).

---

## 4. Inputs: one model for everything

**The phase's input field** has three visible modes:

| Mode | Meaning | Effect | Result in the conversation |
|---|---|---|---|
| **Ask** | "Why …?", "What happens if …?" | changes nothing | answer card |
| **Change** | "Do X differently" | revision of the phase | proposal card with diff and Accept/Discard. For direct revisions: card "changed, please review" |
| **Answer** | Only visible when questions are open | Questions appear *one by one*, each with its own answer field. "Answer all" submits them together. | phase continues |

- **Context chips.** Clicking an element attaches a chip to the input field, for example `class:Expense` from a diagram, `REQ-3` from a card, a code line or a diagnosis. This replaces the separate comment field in the diagram, "Send to code" and the Focus selector.
- **Cross-phase effects are announced.** Example: a test diagnosis is really a code bug. Then the card offers "Hand to the code phase", and the conversation says: "This changes the code. Afterwards tests and deployment become stale."
- **Maintenance.** New changes are created in the project thread ("I would like …"). aise classifies them, asks clarifying questions in the same thread and then opens change mode.

**Writing directly:**
- **Requirements:** inline editing of a card (title, description, acceptance criteria) or source.
- **Design:** Mermaid source with live preview. This already exists, but is offered directly at each diagram.
- **Code and tests:** editor.
- **On save:**
  1. aise immediately checks whether the change fits with the rest (drift, trace, checks).
  2. The result appears as a card in the conversation, for example: "Your change to `storage.py` deviates from the class diagram. [Update design] [Revert code] [Keep as is]"
  3. This makes the *code ↔ design* path (C2) directly visible in the workflow.

---

## 5. "Next step": the rules

A pure function `next_step(project) -> NextStep` with title, explanation, main action and target phase. It is easy to test. Priority from top to bottom:

| State | Card | Main action |
|---|---|---|
| Agent running | "aise is working: *test-writer* is writing `tests/…` (3:12)" | – (Cancel) |
| Last run failed | error in plain language and cause | "Retry" or a suitable alternative |
| Open questions | "aise needs 2 answers" | open Answer mode |
| Proposal waiting | "Proposal: 2 files changed" + effect | "Review" (scrolls to the card) |
| Tests red | diagnosis summarised, test bug or code bug | "Fix tests" or "Hand to code" |
| In review | "Review the result and approve it" + what changed since the last approval | "Approve" |
| Stale | "Requirements have changed (REQ-9). This phase must catch up." | "Update" |
| Change open, step finished | "Step 3/5 done. Continue with tests." | "Continue" (jumps into the phase and starts it) |
| Phase approved, next not started | "Design is approved. Continue with code." | "Generate code" |
| Everything approved | "Everything approved. Start a change?" | focus on project thread |

This also gives the fix for **change mode:**
- A step only counts as done once the phase is approved.
- A step that ends with questions or an error stays *active*. Answers or a new attempt happen in the phase.
- "Continue" always means: "go to the phase of the current step".

---

## 6. The pipeline played through

Template for the acceptance test, on the "To-do" project:

1. **Create project.** Name and description, then you land on *Requirements*. The card says: "aise is creating requirements …" with progress.
2. **P1 clarifying questions.** Card "2 questions"; you answer them one by one. The requirements appear as cards; acceptance criteria can be edited inline.
   - To change something, use "Change" mode with the chip `REQ-3`. A proposal with diff appears; you accept it and approve.
3. **P2 Design.** Diagrams are rendered, decisions next to them.
   - "Ask" with the chip `D-4` answers "Why SQLite?".
4. **P3 Refinement.** Click `class:Task`, then "Change": "Task needs a due date". The proposal shows all affected diagrams.
   - Alternatively: "Self-review" as a secondary action. Its findings appear as cards.
5. **P4 Code.** Progress per file. Afterwards you see the file tree and editor and a "Follows the design" view: classes and calls against the diagrams.
6. **P5 Tests.** Plan → runs. Red tests appear with a diagnosis in the conversation. "Fix" creates a proposal **that has been tested beforehand** (point from the walkthrough). Then accept, the tests run, then approve.
7. **P6 Deployment.** Files, verification in Docker, "Run it yourself" with a command to copy and a link to the running app.
8. **P7 Maintenance.** In the project thread: "Tasks should have priorities". aise classifies, asks clarifying questions, then the change banner appears. Each step leads through its phase; at the end comes the change report.
9. **Change code by hand.** Edit `service.py` in the editor and save. The card reports the deviation from the design; you click "Update design". A design proposal follows.

---

## 7. Implementation in stages

The stack stays FastAPI + Jinja + HTMX + SSE, with a CSP without inline scripts (see `SPEC-web-shell.md`). A new JS library would only be allowed after asking, but is not needed.

Work on branch `ui-redesign`. Every stage stays runnable, the tests stay green. The old view stays until stage 3 is finished.

| # | Stage | Content | Evidence | Effort |
|---|---|---|---|---|
| 0 | Specification | Add this plan as an addendum to `SPEC-web-shell.md` (screens, routes, acceptance criteria). Clarify what is open in the "Decisions" section. | spec approved | S |
| 1 | `next_step` and phase page | Pure function `next_step` with table tests. Route `/p/{slug}/phase/{name}` with stepper, card and artefact. The old tabs become sub-views. | route and unit tests | M |
| 2 | Unified input field | Endpoint `POST /phases/{name}/message` with `mode ∈ {ask, change, answer}` and optional chips. It dispatches to existing actions (orchestrator ask, revise, answer_questions, comment, send-to-code). One conversation per phase. The old input places are removed. | route tests per mode | M |
| 3 | Cards in the conversation | Proposal (diff, Accept/Discard), test run, diagnosis, error and progress as cards in the conversation. Progress shows agent, step, duration and "Cancel". Errors are translated into plain language (table GateError/ModelUnavailable/… → text + action). | snapshot and route tests | M |
| 4 | Writing directly | Inline editing of requirement cards. Editor at every diagram and every file. On save aise checks automatically (drift/checks) and shows a card with a way out. "Sync hand edits" is removed. | tests for edit → card | M |
| 5 | Change mode | Banner with steps. A step is only done after approve. "Continue" jumps into the phase. Changes are created in the project thread. | maintenance tests | S–M |
| 6 | Trace drawer | Chain requirement → diagram → code → test with jumps. Click on `@trace` in the editor. | route tests | S |
| 7 | Check test proposals beforehand | A proposal is only shown once its test run is available. The result is shown on the card. | agent tests | S |
| 8 | Acceptance | Rewrite the browser checklist (`docs/web-checklist.md`). Play through the run from section 6 with To-do. It also counts as a small showcase for the submission. | checklist + walkthrough doc | M |

Rough estimate: 6–8 working days. With the presentation on 7 or 14 Dec in mind, this means:
- **Stages 1–3 are the core.** They solve the problem "where do I type, what comes next".
- **Stages 4–7 by priority.** If time is short, 6 and 7 move later.

---

### Implementation status (25 Nov 2026)

| # | Status | Commit |
|---|---|---|
| 0 | Addendum in `SPEC-web-shell.md` (section Screens) | `84b8fed` |
| 1–3 | Pipeline, phase page with "Next step" (`web/nextstep.py`), one conversation per phase with input field (Ask/Change/Answer), chips, plain-language errors (`web/explain.py`), progress card with timer; old chat, revise field and comment box removed | `84b8fed` |
| 4 | After saving: which phases are stale (with links) and a hint about code↔design alignment. Inline editing of requirement cards still open (source editor available). | `8782c84` |
| 5 | Change banner, step only done after approve, changes and answers in the project conversation | `84b8fed` |
| 6 | Trace drawer with links to the phases and "refer" | `8782c84` |
| 7 | Test proposals run before being shown; a red pre-run is shown on the proposal, the card offers "Discard" | `8782c84` |
| 8 | **open:** run with a real model (To-do), cancelling running agents (decision 5: later) | – |

## 8. Decisions (agreed 25 Nov 2026: recommendations adopted)

1. **One conversation per phase + project thread** instead of one global chat? *Recommendation: yes.* The backend already stores conversations per phase (`.aise/conversations/<phase>.jsonl`).
2. **Advance automatically in change mode?** After an approve the next step starts immediately instead of waiting for "Continue". *Recommendation: no, but the card leads there in one click.* The developer stays in control, as the assignment requires.
3. **UI language:** keep English (code, artefacts and docs are in English)? *Recommendation: English.*
4. **Old view:** remove after stage 3, or keep as a fallback until submission? *Recommendation: remove.* Two UIs mean double maintenance.
5. **Cancelling a running agent** (needs cancellation in the runner): in stage 3 or later?
