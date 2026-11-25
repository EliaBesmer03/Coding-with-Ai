# web-shell: manual browser checklist

Automated tests cover the HTTP side (routes, SSE, security, escaping). These steps check what
only a real browser can show: Mermaid rendering, CodeMirror, HTMX swaps, the CSP in practice.
Run once per checkpoint and before the demo. Tick the boxes in a copy or note the date below.

## Setup

```bash
uv run aise serve --stand-in --workspaces /tmp/aise-check
```

Open <http://127.0.0.1:8000> in Chrome (or Safari). Keep the developer console open
(View → Developer → JavaScript Console).

## Checklist

**Start page and live workflow (Checkpoint A)**
- [x] The page loads without errors in the console; the "stand-in agents" banner is visible.
- [x] Create a project "Todo" → you land on its page with five phases in the rail.
- [x] Click **Start** on Requirements → the activity log shows "requirements → working", then a
      commit, then "requirements → in review"; the rail updates without a page reload.
- [x] Click **Approve** → Design gets a **Start** button.
- [ ] With the Requirements tab open, answer the open questions in the chat → once the rail shows
      "in review" again, the tab shows the revised requirements without clicking the tab.
- [x] Send a chat message → it appears with "thinking…", then the reply (or a readable error if no
      model is configured).

**Artefacts (Checkpoint B)**
- [x] Requirements tab shows a card for REQ-1; clicking **REQ-1** opens the trace panel.
- [x] After approving Design, the Diagrams tab shows the class diagram **rendered** (not only the
      source text). No CSP errors about `eval`/`Function` in the console.
- [x] Click **edit** on the diagram → CodeMirror opens on the left, preview on the right; typing
      `+due: date` into the class re-renders the preview within a second.
- [x] Save → a notice "Saved … as commit …"; the rail shows later approved phases as stale.
- [x] Open `src/app/task.py` in the Code tab → Python highlighting and line numbers; the trace tags
      under the editor link to the trace panel.
- [ ] Edit `src/app/task.py` in VS Code, switch back to the browser → the sync notice reports the
      file and the design shows "drift suspected".

**History, review, export (Checkpoint C)**
- [ ] History tab lists commits with authors; opening one shows a side-by-side diff with the
      changed lines highlighted.
- [ ] On a phase in review, **Review changes** shows the artefacts as approved vs now.
- [ ] Start page → **Export** → notice with the target folder.
- [ ] Turn off Wi-Fi and reload: everything above still works (no CDN).

**Design phase (P2, real agent: `aise serve` without `--stand-in`)**
- [ ] After approving the requirements, start the design phase → the Diagrams tab shows the
      use case, class, one sequence per use case, component and deployment diagrams, in that
      order, each rendered by Mermaid without an error box.
- [ ] Below the diagrams the decision log lists D-1, D-2, …; clicking an affected element
      (e.g. `class:Task`) opens the trace panel.
- [ ] In the chat, "Why is Task an entity?" gets an answer that cites a decision (D-n).

**Design refinement (P3, real agent)**
- [ ] Hovering over a class, actor, use case, component or node in a diagram shows a pointer;
      clicking `Task` in the class diagram opens the comment box with `class:Task`
      (also try a sequence participant and a deployment node).
- [ ] *Ask* answers inside the box without changing a file (History shows no artefact commit).
- [ ] *Request change* ("Call it TodoItem and add a priority") → the rail shows "proposal
      pending", the Diagrams tab shows the proposal with explanation, impact and one
      side-by-side diff per changed diagram; Approve is not offered meanwhile.
- [ ] *Accept* updates all affected diagrams; an approved code phase turns stale.
      *Discard* leaves everything as it was.
- [ ] *Review design* lists up to five suggestions; accepting two one after another works.

**Code generation (P4, real `CodeAgent` with deterministic seeded inputs)**
- [x] The Code tab lists every generated source and metadata file and renders a side-by-side
      source diff for a pending revision, including its explanation and impact.
- [x] Clicking **REQ-1** follows the trace through `use-case:UC-1`, `class:Task` and the generated
      `src/todo/domain.py`; the code link opens the generated source.
- [x] **Accept** commits the proposed source change, removes both the proposal panel and pending
      badge, and offers **Approve** only after the decision is complete.
- [x] **Discard all** removes the proposal without changing `src/todo/service.py`, then offers
      **Approve** for the unchanged reviewed code.
- [x] Proposal accept/discard, source inspection and trace navigation produce no browser-console
      errors or warnings. The live browser pass caught and fixed a stale proposal/rail refresh.

**Testing (P5, real `TestAgent` with deterministic seeded inputs)**
- [x] After approving code, **Start** on Tests produces a linked run; the Tests tab shows the
      plan, every managed test file with its hash status, the selected/full run state, and the
      next action without requiring source knowledge.
- [x] An injected assertion failure is visible as `needs_input`, with grouped diagnoses and the
      exact failing node ID; stale or unreadable evidence is labelled rather than shown as a
      current pass.
- [x] A product-code diagnosis offers **Send to code** only when code can be revised; a test
      revision is offered as a proposal and changes no test file until **Accept**.
- [x] Accepting a test proposal runs selected tests first and then the full suite; only the
      linked passing full run enables **Approve**. A passing selected-only run is not final.
- [x] **Analyze test strength** shows mutation outcomes and the controlled-defect proof
      (baseline → injected diff → failing mapped test → exact restoration → passing full run).
- [x] Model, report and failure text is escaped as text, trace/source links resolve, keyboard
      navigation follows the tab order, and the browser console stays clean.
- [x] **Run all** and **Re-run failed** each produce one background operation; a second click
      while busy is refused with a readable notice rather than racing the first operation.

**P5 environment status (2026-11-06)**
- [ ] Not run in a real browser in this environment: no browser automation surface was available.
      The checklist above is the required manual pass; automated HTTP/escaping tests pass.
      Superseded 2026-11-14/18: headless Playwright Chromium pass recorded under Runs.
- [x] Real Docker P5 tests pass when the daemon is reachable: all six marked tests passed against
      Docker `29.9.2`, covering pass/coverage, selected reruns, injected failures, collection
      errors, timeouts without lingering containers, read-only/network isolation and exact
      restoration. The sandboxed daemon needs approval; without it the suite fails honestly with
      `TestExecutionError(daemon)` rather than using the host.
- [ ] Live P5 showcase evaluation is blocked: the P5 harness and its offline tests exist, but the
      committed P4 source fixtures (`tests/phases/testing/eval/sources/<case>/`) are absent. A live
      attempt reached the harness and failed at the first missing `todo-cli` fixture before any
      model call; it wrote `docs/eval/testing-2026-11-06-unknown.md` as partial evidence. A P4
      fixture-generation retry also failed: `library-web` reached repair but had no available
      coding model after 14 calls, while `group-chat` failed in the planner after one call. The
      provider report records rejected OpenAI keys, exhausted Gemini free-tier quota, missing
      Anthropic auth and Ollama timeouts; it is saved as
      `docs/eval/codegen-2026-11-06-gemini-gemini-3-flash-preview-partial-library-web-group-chat.md`.

**Project screen (restructured 2026-11-25)**
- [x] Every phase, Maintenance and History open as their own page; the pipeline marks the open one.
- [x] The Next step card names one action that fits the state (start, answer, review proposal,
      approve, update stale, try again, go to next phase).
- [x] Clicking a diagram element adds a reference chip to the composer; "refer" on a
      requirement or decision does the same.
- [x] The composer shows only the modes that apply (Ask / Change / Answer) and one field per
      open question.
- [x] Wide tables scroll inside the artefact area instead of covering the conversation.
- [x] After clicking a Next step button (focus stays on it) the card still updates when the run
      ends; returning to a background tab reloads every region (2026-11-25, habit tracker).
- [x] After Start and after a Change, the Next step card, the conversation (no lingering timer)
      and the composer update without reloading (Playwright on a stand-in server: all five
      regions are requested; before the fix htmx kept only the last request queued on <body>).
- [x] The project opens on an overview: one tile per phase with status and one key number.
- [x] Long details are folded: test plan/runs/coverage, requirement criteria, long messages.
- [ ] A long run shows the progress card with a running timer (needs a live model run).

**Errors are visible**
- [x] Stop the server and click a button → a toast says the server cannot be reached.
- [x] Click *Approve* on a phase whose predecessor is not approved (e.g. via a stale tab) →
      a toast shows the refusal instead of nothing happening.

## Runs

| Date | Browser | Who | Result / notes |
|---|---|---|---|
| 2026-11-05 | Codex in-app browser | Codex | P4 pass: draft diff, trace, accept and discard; console clean. |
| 2026-11-06 | — | Codex | P5 browser pass not performed (no browser surface); real Docker tests passed, live evaluation blocked by unavailable P4 fixtures/providers. |
| 2026-11-14 | Playwright Chromium (headless) | Claude | P5 pass (rerun 2026-11-18, all 16 checks green) with real `TestAgent`/`CodeAgent` revise+accept, seeded P1-P4 drafts, `ScriptedLLM` and a deterministic fake test adapter (no Docker): generation, failure+diagnosis, Send to code, stale/unreadable labels, Re-run failed, Run all, double-click refusals, proposal accept (selected→full; selected-only pass refused), mutation proof, Approve, both error toasts. Console: 0 warnings, 0 page errors, no CSP violations; only errors are the deliberately provoked 409 refusals and the stopped-server step. Fixed: proposal Accept/Discard replaced the whole `#rail` (inherited `outerHTML`), failed accept showed a generic 500, busy second click said "nothing to revise". |
| 2026-11-25 | Playwright Chrome | Claude | Restructured project screen on the expenses, recipe-box and todo-demo workspaces: pipeline, Next step card, per-phase conversation, Answer mode with question fields, chip from a diagram click. Console: only the missing favicon. Fixed: wide test tables overlapped the conversation. |
| 2026-11-25 | Playwright Chrome (light + dark) | Claude | Design pass: tokens with light/dark, timeline pipeline with SVG icons, breadcrumbs, new home, Mermaid theme per scheme, safe inline Markdown in messages. Home, overview, design, tests, deployment and maintenance checked in both schemes; no page errors. |
