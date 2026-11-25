# Spec: web-shell

Module id: `web-shell` · Depends on: `workflow` (and through it store, adapter, agent-core)
Package: `src/aise/web/` · Inherits stack, commands, style, testing and boundaries from
[SPEC.md](SPEC.md).

## Objective

The developer's only interface to aise: a local web app where they see every artefact, talk
to the orchestrator, edit artefacts directly, approve phases, and watch the agents work live.
It turns the workflow's guarantees into something visible in a 12-minute demo.

It is the main evidence for:
- **C3 (usability):** clear workflow with one screen per project; artefacts visible and
  editable; the developer intervenes at every step; live "what the agent is doing"; errors
  shown as messages, never stack traces.
- **C5 (developer ↔ code):** click a requirement → its diagram elements, code and tests;
  click a code element → the requirements it serves.
- **C2 (alignment):** stale/drift marks with reasons on the phase rail, history with the files
  each change touched.

**User:** one developer on their own machine (the demo laptop).

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Live updates | **Server-Sent Events**: one stream per project carries `WorkflowEvent`s; actions are normal POST requests (HTMX). |
| Editing | **Browser editor for requirements, diagrams (live Mermaid preview) and code**; saving is a developer commit with the same stale/drift rules as hand edits. A **Sync** button (and a check when the page regains focus) adopts edits made in VS Code. |
| JS libraries | **Vendored** HTMX (+ SSE extension) and Mermaid in `src/aise/web/static/vendor/`, pinned versions, no CDN at runtime. |
| Editor and diffs | **CodeMirror 6** (Python and Markdown highlighting, line numbers, search) for every editable artefact, and **side-by-side diffs** with `@codemirror/merge` (history, and "Review changes" before approving). Bundled **once** by `scripts/build-editor.sh` (npm + esbuild, pinned versions) into `static/vendor/codemirror.bundle.js`, which is committed; no Node or internet needed at runtime. |
| Projects | **Project list + "New project"** on the start page (all workspaces under `workspaces/`), switching without restart, **Export** button to `showcases/<slug>/`. |

New dependencies (part of this approval): Python `fastapi`, `uvicorn`, `jinja2`,
`python-multipart`; dev `httpx` (FastAPI test client). JavaScript (bundled, build-time only):
`codemirror`, `@codemirror/merge`, `@codemirror/lang-python`, `@codemirror/lang-markdown`,
`esbuild`, pinned in `tools/editor/package-lock.json`.

## Screens

> **Restructured 2026-11-25** (plan: `tasks/ui-redesign-plan.md`). The project page is now
> *pipeline | phase page | conversation*:
> - **Pipeline (left):** one link per phase with status icon and hints (questions, proposal,
>   failure, hand edit), then Maintenance and History. It carries no actions.
> - **Phase page (middle):** a **Next step** card computed by `web/nextstep.py` (`decide` is a
>   pure, table-tested function) with exactly one main action, then the phase's artefact view
>   (the former tab) and "Changes since approval". Errors are explained in plain language
>   (`web/explain.py`) with the raw message under "Technical details".
> - **Conversation (right):** the phase's own conversation (`.aise/conversations/<phase>.jsonl`;
>   maintenance/history use the orchestrator's "project conversation") and **one composer**
>   with modes *Ask* (changes nothing), *Change* (revise; on the project thread: start a P7
>   change) and *Answer* (one field per open question). Clicking a diagram element or "refer"
>   on an id adds a reference chip (`[focus: …]`). A progress card names the running
>   operation and its elapsed time.
> - **Change banner (header):** the steps of an open P7 change; a step counts as done only
>   when its phase is approved again.
>
> Routes: `GET /p/{slug}?phase=…`, `GET /p/{slug}/step/{page}`, `GET|POST
> /p/{slug}/conversation/{page}`, `GET /p/{slug}/composer/{page}`, `GET /p/{slug}/banner`,
> `POST /p/{slug}/phases/{name}/retry|update`. The old chat panel, the rail's revise field
> and the diagram comment box were removed. The sketch below is the original layout.


```
┌ Start page ──────────────────────────────────────────────────────────────────┐
│ Projects: todo · library · ...   [Open] [Export]      [+ New project: name, description] │
└──────────────────────────────────────────────────────────────────────────────┘
┌ Project page ────────────────────────────────────────────────────────────────┐
│ Phase rail          │ Artefact tabs                          │ Chat (orchestrator) │
│ ● Requirements ✓    │ [Requirements][Diagrams][Code][Tests]  │ developer: why ...? │
│ ● Design  ⚠ stale   │ [Deployment][History]                  │ aise: asked design  │
│   (REQ-2 changed)   │                                        │  agent → ...        │
│ ● Code   ◐ review   │  requirement cards / rendered Mermaid  │ actions: ask_phase  │
│ [Start][Approve]    │  with source editor / file tree +      │ [message ......][→] │
│ [Revise: ______]    │  editor / test files / commits + diff  │                     │
│ [Sync hand edits]   │                                        │ Activity (live)     │
│                     │  Trace panel: REQ-2 → class:Task →     │ model_call, tool... │
│                     │  src/todo/task.py:3 → tests/...        │                     │
└─────────────────────┴────────────────────────────────────────┴─────────────────────┘
```

- **Review changes:** before approving, the developer opens a side-by-side diff of every
  artefact of that phase between its last approval (or nothing, if never approved) and now,
  e.g. what the design agent changed after a requirement change.
- **Phase rail:** status badge per phase (not started / working / needs input / in review /
  approved / stale), approved by/at, stale reason (which phase changed, which files), drift
  mark, last error, open questions; buttons enabled only when the gate allows (from
  `phases.can_*`), all disabled while the workflow is busy.
- **Requirements tab:** cards rendered from `RequirementsDoc` (id, title, type, priority,
  acceptance, source), open questions highlighted; "Edit" opens the markdown source in
  CodeMirror.
- **Diagrams tab:** each `design/*.mmd` rendered by Mermaid next to its source in CodeMirror;
  editing re-renders the preview live; tagged elements list their trace IDs.
- **Code tab:** file tree of `src/` and `tests/`; CodeMirror with Python highlighting and line
  numbers; trace tags linked; editable.
- **Tests / Deployment tabs:** files of those phases (test reports are added by the `testing`
  module later).
- **History tab:** commits (author, reason, files, time); click shows each changed file
  side by side (before │ after) with in-line change highlighting.
- **Trace panel:** opened by clicking any `REQ-n`, `UC-n` or element: definition, where it is
  realised (in flow order), and `uncovered()` gaps.
- **Activity:** live agent events (model calls, tool calls, fallbacks, errors) and workflow
  events; errors also appear as a toast with a plain-language message.

## HTTP interface

| Method & path | Does |
|---|---|
| `GET /` | project list + new-project form |
| `POST /projects` | create a workspace + workflow (`name`, `description`) → redirect |
| `POST /p/{slug}/export` | `Workspace.export(showcases/<slug>)` |
| `GET /p/{slug}` | project page |
| `GET /p/{slug}/events` | SSE stream of `WorkflowEvent`s (+ heartbeat) |
| `POST /p/{slug}/phases/{phase}/{start\|approve\|revise}` | workflow action; long-running ones return `202` and report via SSE |
| `POST /p/{slug}/chat` | message (+ focus) → orchestrator, reply via SSE and response fragment |
| `GET /p/{slug}/files/{path}` · `POST` same | view / save an artefact (developer commit via `Workflow.save_edit`) |
| `POST /p/{slug}/sync` | `Workflow.sync_hand_edits()` |
| `GET /p/{slug}/trace/{id}` | trace panel fragment |
| `GET /p/{slug}/history` · `GET /p/{slug}/commits/{sha}` | history list / side-by-side diff of a commit |
| `GET /p/{slug}/phases/{phase}/review` | side-by-side diff of the phase's artefacts since its last approval |
| `GET /p/{slug}/raw/{path}?at={sha}` | file content as `text/plain` (for CodeMirror; `at` optional) |

Responses are HTML fragments for HTMX; errors are fragments with a readable message and a
fitting status code (`400` unsafe path or bad input, `404` unknown project/file, `409` gate
closed or workflow busy, `503` model or Docker unavailable).

**Long operations** (`start`, `revise`, `chat`) run as a background task per project; the
request returns immediately and the result, progress and errors arrive over SSE. The
workflow's lock guarantees one operation at a time; a second request gets `409`.

## Changes to other modules

`artifact-store`: `Workspace.read_at(sha, path) -> str | None` reads an artefact as it was in a
commit (`git show <sha>:<path>`; same path allowlist and commit-hash check as `diff`; `None` if
the file did not exist then), and `Workspace.changed_files(sha) -> list[str]` lists what a
commit touched (already in `history`, exposed for one commit).

### `workflow`

`Workflow.save_edit(changes: list[FileChange]) -> Commit`: saves the developer's browser edits
as a developer commit (same allowlist as agents), then applies the hand-edit stale/drift
rules, exactly as `sync_hand_edits` does for edits made outside aise.

## Agents behind the UI

The phase modules (`requirements`, `design`, …) are not built yet. Until they are,
`aise serve --stand-in` uses simple stand-in agents (like `examples/workflow_demo.py`) and the
UI shows a "stand-in agents" banner. The orchestrator always uses the real model chain from
`config/models.toml`. Real phase agents register later in one place (`aise/web/agents.py`).

## Security (local app, untrusted LLM content)

- Binds to **127.0.0.1** by default; no remote access.
- **Host and Origin checks** on every request (only `localhost`/`127.0.0.1` on the served port):
  blocks DNS rebinding and cross-site POSTs from other tabs.
- **Everything shown is escaped** (Jinja autoescape); requirements are rendered from the parsed
  model, not as raw HTML; no `|safe` on LLM or file content.
- **Mermaid runs with `securityLevel: "strict"`** (no click handlers, no HTML labels) because
  diagrams are LLM-written; the source is passed as text, never as HTML.
- **Content-Security-Policy** `default-src 'self'` (possible because the JS is vendored; no
  inline scripts), `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` (no-referrer made browsers send `Origin: null` on plain form posts, which the same-origin check refused; a `null` Origin now falls back to the Referer).
- **Editor content travels as plain text**: CodeMirror loads files from `/raw/...`
  (`text/plain`, nosniff) and saves via POST; file content is never embedded into HTML or JS.
- **Paths and slugs** go through the store's allowlist / an existing-workspace lookup; unsafe
  → `400`, never a filesystem access outside the workspace root.
- **No stack traces** in responses; details go to the server log.

## Acceptance Criteria

1. `aise serve` starts on `127.0.0.1:8000` (port and workspaces dir configurable); `GET /`
   lists existing workspaces; `POST /projects` creates one and redirects to its page.
2. The project page shows all five phases with their status, stale reasons, drift marks, open
   questions and last error, and only the actions the gate allows.
3. Start/approve/revise call the workflow; long operations return `202` and their progress and
   result arrive on `GET /p/{slug}/events` as SSE in order; a busy workflow gives `409`.
4. Chat sends the message to the orchestrator; the reply and the actions it took are shown;
   orchestrator errors become a readable message.
5. Requirements tab renders cards from `requirements.md`; Diagrams tab contains each `.mmd`
   source for Mermaid; Code tab lists `src/` and `tests/` files.
6. Saving an edit in the browser creates a developer commit; approved downstream phases become
   stale; editing code sets design `drift_suspected`; unsafe paths give `400` and change nothing.
7. Sync adopts edits made outside aise and reports what changed.
8. Trace panel for `REQ-n` lists its definition and every realising element with file and line
   (flow order) and links to them; code view links trace tags back.
9. History lists commits with author, reason and files; a commit shows each changed file side
   by side (before and after content delivered as plain text).
10. "Review changes" for a phase returns, per artefact of that phase, the content at its last
   approval and now (empty "before" if never approved).
11. Export writes `showcases/<slug>/` with `history.bundle`.
12. Security: requests with a foreign `Host` or `Origin` are rejected; LLM-written content with
   `<script>` is shown escaped; responses carry the CSP and nosniff headers; no stack trace
   leaks on errors.
13. The page works without internet (vendored JS); a manual browser check renders a Mermaid
   class diagram, shows live agent events during a stand-in run, edits code in CodeMirror with
   Python highlighting, and shows a side-by-side diff.
14. `scripts/build-editor.sh` rebuilds `codemirror.bundle.js` reproducibly from the pinned
   lockfile; the committed bundle matches a fresh build.

## Project Structure

```
src/aise/web/
├── __init__.py
├── app.py            → FastAPI app factory, middleware (host/origin, headers), error handlers
├── projects.py       → workspace discovery, Workflow cache per slug, background operations
├── routes/           → pages.py, phases.py, chat.py, files.py, trace.py, history.py, events.py
├── agents.py         → which PhaseAgents to use (stand-in until phase modules exist)
├── standin.py        → stand-in phase agents for --stand-in
├── templates/        → base.html, index.html, project.html, partials/*.html
└── static/           → app.css, app.js, vendor/{htmx, htmx-sse, mermaid}.min.js,
                        vendor/codemirror.bundle.js (built, committed)
src/aise/cli.py       → `aise serve` (argparse) → uvicorn
tools/editor/         → package.json + package-lock.json (pinned), editor.js (bundle entry)
scripts/build-editor.sh → npm ci + esbuild → static/vendor/codemirror.bundle.js
tests/web/            → TestClient route tests, SSE test, security tests
```

## Code Style (module-specific)

- Routes stay thin: parse input → call `Workflow`/`Workspace` → render a template.
- One template per fragment under `partials/`; no HTML strings in Python.
- No inline `<script>`/`style` attributes (CSP); behaviour via HTMX attributes and `app.js`.

## Testing Strategy (module-specific)

- **Route tests** with FastAPI's `TestClient` (httpx) against real workspaces in `tmp_path`,
  stand-in agents and `ScriptedLLM` for the orchestrator: every route, status codes, rendered
  content, background operations completing.
- **SSE test:** subscribe, trigger an action, read the expected event sequence.
- **Security tests:** foreign Host/Origin, `<script>` in artefacts, path traversal in file
  routes, unknown slug, error responses without traceback, headers present.
- **Manual browser check** (documented checklist in `docs/`): Mermaid renders, live activity
  updates, editor preview, offline (network off).
- Coverage of `src/aise/web/` ≥ 85 % (templates excluded).

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** render untrusted content escaped; check Host/Origin; keep routes thin; show
  errors as messages.
- **Ask first:** binding to anything but localhost; adding JS libraries beyond the approved
  ones; changing the editor build; loosening the CSP.
- **Never:** offer an approve action anywhere but the explicit button; mark LLM or file
  content `|safe`; expose stack traces; load scripts from a CDN at runtime.

## Success Criteria

- All acceptance criteria covered (1–12 and 14 by automated tests, 13 by the manual checklist).
- `aise serve --stand-in` lets you create the todo project, walk requirements → design → code
  with approvals, change a requirement in the chat, see design/code turn stale, edit a diagram
  with live preview, and open the trace panel for `REQ-1`.

## Decisions on former open questions (2026-10-15)

1. **Diff view:** side-by-side with in-line highlighting (`@codemirror/merge`), in the history
   and as "Review changes" before approval.
2. **Code editor:** CodeMirror 6 (bundled once, committed).

## Open Questions

None.
