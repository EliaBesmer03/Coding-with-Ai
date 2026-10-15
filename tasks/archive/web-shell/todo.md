# Tasks: web-shell

Plan: [plan.md](plan.md) · Spec: [SPEC-web-shell.md](../../../SPEC-web-shell.md)
Every task also clears the project-wide bar: tests pass, `ruff` and `mypy --strict` clean (gate
commands without pipes), no unrelated changes. Tests use FastAPI's `TestClient`, real
workspaces in `tmp_path`, stand-in phase agents and `ScriptedLLM`; no network, no Docker.

---

## Task 1: `Workspace.read_at`

**Description:** `artifact-store`: `read_at(sha, path) -> str | None` via `git show
<sha>:<path>` with the path allowlist and the commit-hash check used by `diff`; `None` if the
file did not exist at that commit. Spec updated.

**Acceptance criteria:**
- [x] Returns the old content of a changed file and `None` for a file added later
- [x] Rejects non-hash shas (`HEAD`, `--output=x`) and disallowed paths (`.git/config`, `../x`)

**Verification:** `uv run pytest tests/store -q`

**Dependencies:** None · **Files:** `src/aise/store/{git,workspace}.py`,
`tests/store/test_read_at.py`, `SPEC-artifact-store.md` · **Scope:** S

---

## Task 2: `Workflow.save_edit`

**Description:** `Workflow.save_edit(changes) -> Commit`: under the operation lock, save the
developer's edits with the agent-facing allowlist as a developer commit, then apply the
hand-edit stale/drift rules (as `sync_hand_edits`), persist and emit events.

**Acceptance criteria:**
- [x] Editing `requirements.md` after design was approved → developer commit, design stale
- [x] Editing code after design was approved → design `drift_suspected`; unsafe path → `UnsafePathError`, nothing committed

**Verification:** `uv run pytest tests/workflow -q`

**Dependencies:** None · **Files:** `src/aise/workflow/workflow.py`,
`tests/workflow/test_save_edit.py`, `SPEC-workflow.md` · **Scope:** S

---

## Task 3: App skeleton, security, start page

**Description:** Add the approved Python deps. `create_app(settings)` with middleware
(Host/Origin allowlist, CSP, nosniff, referrer policy, error pages without tracebacks),
Jinja templates (`base.html`, `index.html`), static files incl. vendored HTMX, htmx-sse and
Mermaid (fetched pinned by `scripts/build-editor.sh vendor`), project registry (discover
workspaces, create via `Workflow.create`), stand-in agents, CLI `aise serve [--port]
[--workspaces] [--stand-in]` bound to 127.0.0.1.

**Acceptance criteria:**
- [x] `GET /` lists workspaces; `POST /projects` creates one (slug from name) and redirects; duplicate/invalid names give a readable `400`
- [x] Foreign `Host` or `Origin` → `403`; every response has CSP `default-src 'self'`, nosniff, no-referrer; a forced server error shows a message, no traceback
- [x] `aise serve --help` works; the app factory binds the stand-in agents when asked and shows the banner

**Verification:** `uv run pytest tests/web/test_app.py tests/web/test_security.py -q`

**Dependencies:** None (uses workflow) · **Files:** `pyproject.toml`, `src/aise/cli.py`,
`src/aise/web/{__init__,app,projects,standin,agents}.py`, `src/aise/web/templates/{base,index}.html`,
`src/aise/web/static/**`, `scripts/build-editor.sh`, `tests/web/{conftest,test_app,test_security}.py`
· **Scope:** M (larger file count is mostly static/template)

---

## Task 4: Project page with phase rail and actions

**Description:** `GET /p/{slug}` renders the three-column page; the phase rail partial shows
status, approved by/at, stale reason, drift, open questions, last error, and enables only the
allowed actions (`phases.can_*`, busy). `POST .../phases/{phase}/start|revise` start a
background operation and return `202` + the updated rail; `approve` is immediate. Busy → `409`,
gate closed → `409` with the reason, unknown slug/phase → `404`.

**Acceptance criteria:**
- [x] AC 2: rail shows every phase with status and reasons; only allowed buttons enabled
- [x] AC 3 (HTTP part): start returns `202`, the operation completes in the background (awaitable in tests), approve commits as the developer; second start while busy → `409`
- [x] Agent failure during a background operation leaves a readable `last_error` in the rail

**Verification:** `uv run pytest tests/web/test_phases.py -q`

**Dependencies:** Task 3 · **Files:** `src/aise/web/routes/{pages,phases}.py`,
`src/aise/web/projects.py`, `templates/project.html`, `templates/partials/rail.html`,
`tests/web/test_phases.py` · **Scope:** M

---

## Task 5: SSE events and live activity

**Description:** `GET /p/{slug}/events` streams `WorkflowEvent`s per project (one queue per
client, heartbeat, client disconnect cleanup) as SSE with an HTML fragment for the activity
panel and the event kind as SSE `event:` name so HTMX can refresh the rail.

**Acceptance criteria:**
- [x] AC 3 (live part): starting a phase yields `phase working` → agent/commit events → `phase in_review` on the stream, in order
- [x] Two clients receive the same events; a disconnected client's queue is removed
- [x] Event fragments escape payload text (`<script>` in an agent message arrives escaped)

**Verification:** `uv run pytest tests/web/test_events.py -q`

**Dependencies:** Task 4 · **Files:** `src/aise/web/routes/events.py`, `src/aise/web/projects.py`,
`templates/partials/event.html`, `static/app.js`, `tests/web/test_events.py` · **Scope:** M

---

## Task 6: Chat panel

**Description:** `POST /p/{slug}/chat` (message, focus) runs `Workflow.chat` as a background
operation; the reply and its actions are appended to the chat panel (via SSE and a fragment
for the returned request); orchestrator errors become a readable chat message.

**Acceptance criteria:**
- [x] AC 4: ScriptedLLM change request → reply with `change_phase(...)` in actions; rail shows the stale phases afterwards
- [x] Chat history is rendered from the orchestrator conversation on page load
- [x] Orchestrator failure → chat shows a plain message, rail/workflow stay usable

**Verification:** `uv run pytest tests/web/test_chat.py -q`

**Dependencies:** Task 5 · **Files:** `src/aise/web/routes/chat.py`,
`templates/partials/chat.html`, `tests/web/test_chat.py` · **Scope:** S

---

## Checkpoint A: after Tasks 1–6
- [x] AC 1–4 and 12 covered; all tests pass, `ruff` + `mypy` clean
- [ ] Manual (`docs/web-checklist.md`): `aise serve --stand-in`, create project, start/approve requirements, live events visible
- [ ] Review with human before proceeding

---

## Task 7: Artefact tabs (view)

**Description:** Tabs as HTMX fragments: requirements cards from `RequirementsDoc` (open
questions highlighted, format errors shown with line), diagrams (each `.mmd` as text in a
`<pre class="mermaid">` rendered by `app.js` with Mermaid `securityLevel: "strict"`), file
trees for `src/`, `tests/`, `deploy/` + `pyproject.toml`; `GET /raw/{path}?at=` as `text/plain`.

**Acceptance criteria:**
- [x] AC 5: cards, diagram sources and file lists rendered; malformed `requirements.md` shows the error line instead of failing
- [x] `/raw` returns `text/plain` + nosniff; `at=<sha>` returns the old version; unsafe path → `400`
- [x] `<script>` inside requirements, diagrams or code is rendered escaped everywhere

**Verification:** `uv run pytest tests/web/test_artefacts.py -q`

**Dependencies:** Tasks 1, 3 · **Files:** `src/aise/web/routes/files.py`,
`templates/partials/{requirements,diagrams,files}.html`, `static/app.js`,
`tests/web/test_artefacts.py` · **Scope:** M

---

## Task 8: CodeMirror editing, save and sync

**Description:** `tools/editor/` (pinned `package.json`/lockfile, `editor.js` exposing
`window.aiseEditor.{open, mergeView}` with Python/Markdown modes, line numbers, search),
`scripts/build-editor.sh` → `static/vendor/codemirror.bundle.js` (committed). Edit mode loads
`/raw`, saves via `POST /files/{path}` → `Workflow.save_edit`; diagram edit re-renders the
preview live. `POST /p/{slug}/sync` → `sync_hand_edits` with a summary; `app.js` triggers it on
window focus.

**Acceptance criteria:**
- [x] AC 6: saving creates a developer commit, rail shows stale/drift accordingly; unsafe path → `400`, nothing written
- [x] AC 7: a file changed on disk is adopted by `/sync` and reported; nothing to adopt → "no changes"
- [x] AC 14: `scripts/build-editor.sh` rebuilds the bundle from the lockfile; the committed bundle equals a fresh build

**Verification:** `uv run pytest tests/web/test_editing.py -q`; `scripts/build-editor.sh && git diff --exit-code src/aise/web/static/vendor/`

**Dependencies:** Tasks 2, 7 · **Files:** `tools/editor/{package.json,package-lock.json,editor.js}`,
`scripts/build-editor.sh`, `static/vendor/codemirror.bundle.js`, `src/aise/web/routes/files.py`,
`static/app.js`, `tests/web/test_editing.py` · **Scope:** M

---

## Task 9: Trace panel

**Description:** `GET /p/{slug}/trace/{id}`: definition, realisations in flow order (file:line
links that open the right tab/file), `uncovered()` gaps; IDs in cards, diagrams and code views
are links to it.

**Acceptance criteria:**
- [x] AC 8: `REQ-1` lists definition, diagram element, code and test with file and line, in flow order
- [x] Unknown id → "nothing references X"; invalid id format → `400`
- [x] Code view links trace tags back to the panel

**Verification:** `uv run pytest tests/web/test_trace.py -q`

**Dependencies:** Task 7 · **Files:** `src/aise/web/routes/trace.py`, `templates/partials/trace.html`,
`tests/web/test_trace.py` · **Scope:** S

---

## Checkpoint B: after Tasks 7–9
- [x] AC 5–8 and 14 covered by tests
- [ ] Manual (browser checklist): edit a diagram with live preview, edit code with highlighting, open trace for REQ-1
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 10: History, side-by-side diff, review changes

**Description:** History tab (commits with author, reason, files, time); commit view lists
changed files, each shown in `aiseEditor.mergeView` with before (`/raw?at=<parent>`) and after
(`/raw?at=<sha>`). `GET /p/{slug}/phases/{phase}/review`: the phase's artefacts at its
`approved_sha` vs now (empty before if never approved); "Review changes" button on the rail.

**Acceptance criteria:**
- [x] AC 9: history lists commits; a commit view lists each changed file with before/after URLs; initial commit has no parent
- [x] AC 10: review for a stale design after a requirement change lists `design/*.mmd` files with approved vs current content; never-approved phase → empty before
- [x] Bad sha → `400`; unknown phase → `404`

**Verification:** `uv run pytest tests/web/test_history.py -q`

**Dependencies:** Tasks 1, 8 · **Files:** `src/aise/web/routes/history.py`,
`templates/partials/{history,commit,review}.html`, `static/app.js`, `tests/web/test_history.py`
· **Scope:** M

---

## Task 11: Export, browser checklist, end-to-end run

**Description:** `POST /p/{slug}/export` → `showcases/<slug>/` (configurable root) with a
result message; `docs/web-checklist.md` (manual AC 13 steps); end-to-end test through HTTP:
create → requirements → design → code with approvals → chat change → stale → edit diagram →
trace → history → export.

**Acceptance criteria:**
- [x] AC 11: export writes artefacts + `history.bundle`; exporting over another project's export → readable `409`
- [x] End-to-end HTTP test passes with stand-in agents and ScriptedLLM
- [x] Coverage of `src/aise/web/` ≥ 85 % (96 %)
- [ ] Checklist executed once in a real browser (AC 13) — `docs/web-checklist.md`, needs a human

**Verification:** `uv run pytest tests/web -q`; `uv run pytest --cov=aise.web --cov-report=term-missing`; manual checklist

**Dependencies:** Tasks 1–10 · **Files:** `src/aise/web/routes/pages.py`, `docs/web-checklist.md`,
`tests/web/test_end_to_end.py` · **Scope:** M

---

## Checkpoint C: module complete
- [x] AC 1–12 and 14 covered by automated tests
- [ ] AC 13 via the manual browser checklist
- [x] Coverage `src/aise/web/` ≥ 85 % (96 %)
- [x] CAPABILITY-MAP updated
- [x] `requirements` spec written
- [ ] Human review (incl. checkpoints A and B, collected during /build auto)
