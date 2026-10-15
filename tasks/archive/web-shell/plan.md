# Implementation Plan: web-shell

Module: `web-shell` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), spec
[SPEC-web-shell.md](../../../SPEC-web-shell.md)). Tasks with full acceptance criteria and
verification steps: [todo.md](todo.md). Finished plans: [archive/](../).

## Carried over

- [ ] agent-core: live tests and `examples/hello_agent.py` against a cloud model once the
  course API keys are in `.env` ([archive](../agent-core/todo.md)).
- [ ] Human review of artifact-store, python-adapter and workflow
  ([store](../artifact-store/todo.md), [adapter](../python-adapter/todo.md),
  [workflow](../workflow/todo.md)).

- [ ] UI polish at the end of the project (developer feedback 2026-10-15: layout not yet
  convincing; functionality first, visual design later).

## Overview

Build the developer's interface: a local FastAPI + HTMX app with a project list, a project
page (phase rail, artefact tabs, orchestrator chat, live activity over SSE), CodeMirror 6
editing, side-by-side diffs (history and review before approval), a trace panel and export.
Every slice is vertical: route + template + behaviour + tests. Stand-in phase agents drive it
until the phase modules exist; the orchestrator runs on `ScriptedLLM` in tests.

## Dependency Graph

```
Task 1  store: Workspace.read_at                      Task 2  workflow: Workflow.save_edit
   │                                                      │
Task 3  app skeleton: deps, CLI `aise serve`, security middleware, vendored htmx/mermaid,
   │    start page (list + create projects), stand-in agents, project registry
   │
   ├── Task 4  project page: phase rail + actions as background operations (202/409)
   │      └── Task 5  SSE event stream + live activity panel
   │             └── Task 6  chat panel (orchestrator)
   │
   ├── Task 7  artefact tabs (view): requirements cards, diagrams (Mermaid strict),
   │           code/tests/deploy file tree, raw text endpoint
   │      ├── Task 8  CodeMirror bundle (build script) + editing + save + sync   (needs 2)
   │      └── Task 9  trace panel
   │
   └── Task 10 history + side-by-side diff + "Review changes"                    (needs 1, 8)
          └── Task 11 export, manual browser checklist, end-to-end stand-in run
```

Tasks 1 and 2 are independent. After Task 3, the chain 4→5→6 (live workflow) and the chain
7→8/9 (artefacts) can be built in parallel by the two of you.

## Architecture Decisions

- **App factory with injected settings** (`create_app(settings)`): workspaces dir, agent
  factory, optional `llm` for the orchestrator. Tests build apps with `tmp_path`, stand-in
  agents and `ScriptedLLM`; `aise serve` builds the real one.
- **Project registry** (`projects.py`): one cached `Workflow` per slug, one background
  `asyncio.Task` per running operation, an event fan-out per project (queues per SSE client).
  Tests can await the running operation instead of sleeping.
- **SSE without extra dependency**: `StreamingResponse` with `text/event-stream`, events
  rendered as HTML fragments (HTMX SSE swaps) plus a JSON payload; heartbeat comments.
- **Security in one middleware**: Host/Origin allowlist, security headers (CSP, nosniff,
  referrer), error pages without tracebacks. Tested once, applies everywhere.
- **Editor content as plain text**: `GET /raw/{path}` (`text/plain`), saves via POST form;
  CodeMirror and the diff view fetch text, nothing is embedded into HTML/JS.
- **CodeMirror bundle built once** (`tools/editor/` + `scripts/build-editor.sh`, pinned
  lockfile) and committed; the build is only re-run when the editor changes.
- **Vendored HTMX / htmx-sse / Mermaid** fetched once by the same script from npm (pinned) so
  every third-party file comes from one reproducible place.

## Task List

### Phase 1: Foundations and live workflow
- [x] Task 1: `Workspace.read_at`
- [x] Task 2: `Workflow.save_edit`
- [x] Task 3: App skeleton, security, start page
- [x] Task 4: Project page with phase rail and actions
- [x] Task 5: SSE events and live activity
- [x] Task 6: Chat panel

### Checkpoint A: after Tasks 1–6
- [x] AC 1–4 and 12 covered by tests; `ruff`, `mypy` clean
- [ ] Manual (browser checklist): create project, start/approve requirements, see live events (verified with curl; browser pending)
- [ ] Review with human before continuing

### Phase 2: Artefacts
- [x] Task 7: Artefact tabs (view)
- [x] Task 8: CodeMirror editing, save and sync
- [x] Task 9: Trace panel

### Checkpoint B: after Tasks 7–9
- [x] AC 5–8 and 14 covered by tests
- [ ] Manual (browser checklist): edit a diagram with live preview, open trace for REQ-1
- [ ] Review with human before continuing

### Phase 3: History, review, closing
- [x] Task 10: History, side-by-side diff, review changes
- [x] Task 11: Export, browser checklist, end-to-end run

### Checkpoint C: module complete
- [x] AC 1–12 and 14 covered by automated tests
- [ ] AC 13 via the manual browser checklist (`docs/web-checklist.md`)
- [x] Coverage of `src/aise/web/` ≥ 85 % (96 %)
- [x] CAPABILITY-MAP updated
- [x] Next spec (`requirements`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| CodeMirror 6 bundling (ESM, many packages) misbehaves | Med | Isolated in Task 8; pinned lockfile; small entry file exposing a tiny `window.aiseEditor` API; bundle size checked |
| SSE flaky in tests / buffering | Med | Test the event generator and the streaming route separately; heartbeat; registry exposes the running task to await |
| XSS via LLM-written artefacts or Mermaid | High | Autoescape, no `|safe`, Mermaid `strict`, raw text endpoint with nosniff, CSP; dedicated tests with `<script>` payloads |
| Long LLM operations block requests | Med | Background tasks + `202`; workflow lock → `409`; UI disables buttons while busy |
| Manual browser checks forgotten | Med | Written checklist in `docs/web-checklist.md`, ticked at Checkpoints A–C |
| `npm audit`: 2 low (KaTeX prototype pollution via Mermaid 11.17.2; needs pre-existing pollution, only math labels) | Low | Deferred: fix needs Mermaid 12.2.0 (2 days old, new major). Mermaid runs `strict`. Review on 2026-11-01 |
| Demo depends on stand-in agents until phase modules exist | Low | Visible banner; same `PhaseAgent` contract, swap in `aise/web/agents.py` later |

## Open Questions

None. Decisions are recorded in [SPEC-web-shell.md](../../../SPEC-web-shell.md).
