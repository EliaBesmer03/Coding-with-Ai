# Tasks: artifact-store

Plan: [plan.md](plan.md) · Spec: [SPEC-artifact-store.md](../../../SPEC-artifact-store.md)
Every task also has to clear the project-wide bar: tests pass, `ruff` and `mypy --strict` clean,
no unrelated changes. Tests use real git in `tmp_path`; no LLM, no network.

---

## Task 1: Workspace create/open and one commit per save

**Description:** The thinnest end-to-end path. `Workspace.create(root, name, description)`
runs `git init -b main`, writes the layout skeleton (`.aise/project.toml`, `.gitignore`,
empty `design/`, `src/`, `tests/`, `deploy/` kept with `.gitkeep`) and makes the initial
commit. `Workspace.open` validates the workspace. `save(changes, author, reason)` writes the
files and makes exactly one commit; `history(path=None, limit)` returns `Commit`s with
author, reason, time and files. Includes the models (`Author`, `FileChange`, `Commit`), the
errors and the git wrapper.

**Acceptance criteria:**
- [x] `create` produces the layout, `project.toml` and one initial commit; `open` on a plain directory raises `WorkspaceNotFoundError`
- [x] `save` with 3 files → exactly one new commit; `history()[0]` has the same author (kind + name), reason and file list
- [x] `history(path)` returns only commits touching that path; results do not depend on the host's git config

**Verification:**
- [x] `uv run pytest tests/store/test_workspace.py -q`
- [x] `uv run ruff check . && uv run mypy src tests`

**Dependencies:** None (agent-core not needed)

**Files likely touched:** `src/aise/store/{__init__,models,git,workspace}.py`,
`tests/store/test_workspace.py`

**Estimated scope:** M

---

## Task 2: Path allowlist and write safety

**Description:** One function validates every workspace path before any filesystem access:
relative POSIX path, no `..` after normalisation, resolved path (symlinks followed) inside the
resolved root, and matching the allowlist (`requirements.md`, `README.md`, `design/*.mmd`,
`src/**`, `tests/**`, `deploy/**`). `kind_of(path)` maps allowed paths to `ArtifactKind`.
`save` additionally enforces: deletes only for git-tracked files, ≤ 1 MB per file, ≤ 200
files per call, and no content containing the value of a `*_API_KEY`/`*_TOKEN`/`*_SECRET`
environment variable. A rejected `save` changes nothing (validate all changes first).

**Acceptance criteria:**
- [x] Rejected with `UnsafePathError`: `.git/hooks/pre-commit`, `.aise/project.toml`, `.gitignore`, `/etc/passwd`, `src/../.git/config`, `design/x.txt`, a symlink in `src/` pointing outside; workspace and `.git/` unchanged afterwards
- [x] Deleting an untracked file, a >1 MB file, 201 files or content with an env secret are rejected; nothing from that `save` is written or committed
- [x] `kind_of` returns the right `ArtifactKind` for every allowed path pattern

**Verification:**
- [x] `uv run pytest tests/store/test_paths.py -q`

**Dependencies:** Task 1

**Files likely touched:** `src/aise/store/paths.py`, `src/aise/store/workspace.py`,
`src/aise/store/errors.py`, `tests/store/test_paths.py`

**Estimated scope:** M

---

## Checkpoint A: after Tasks 1–2
- [x] All tests pass, `ruff` + `mypy` clean
- [x] Every path in the spec's Security section is rejected
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 3: requirements.md parse/render

**Description:** `RequirementsDoc` (front-matter: project, version; requirements; open
questions) and `Requirement` (id, title, type, priority, source, description, acceptance) as
Pydantic models. `parse(text)` reads the format from the spec, tolerant of whitespace and
`-`/`*` list markers, strict on IDs, enums and duplicates; errors name the line.
`render(doc)` writes the canonical format. `Workspace.requirements()` /
`save_requirements(doc, author, reason)` use them (save bumps `version`).

**Acceptance criteria:**
- [x] `parse(render(doc)) == doc` for a doc with all fields; `render(parse(text)) == text` for canonical text
- [x] Malformed input (unknown priority, missing title, duplicate `REQ-2`, bad ID) raises `ArtifactFormatError` with the line number
- [x] `save_requirements` writes `requirements.md` in one commit and bumps `version`

**Verification:**
- [x] `uv run pytest tests/store/test_requirements.py -q`

**Dependencies:** Task 2

**Files likely touched:** `src/aise/store/requirements.py`, `src/aise/store/workspace.py`,
`tests/store/test_requirements.py`

**Estimated scope:** M

---

## Task 4: Hand edits: uncommitted changes, adopt, diff

**Description:** `uncommitted_changes()` lists workspace files changed, added or deleted
outside aise (from `git status --porcelain`, excluding gitignored files).
`adopt_changes(author, reason)` commits exactly those files as one commit (only allowed paths;
others are reported, not committed). `diff(sha)` returns the unified diff of a commit.
`developer_author()` reads the global git identity, falling back to `developer`.

**Acceptance criteria:**
- [x] Editing `src/x.py` and deleting `design/class.mmd` by hand → both listed; `adopt_changes` commits them with a developer author and the list is empty afterwards
- [x] A hand-created file outside the allowlist (e.g. `notes.txt`) is reported but not committed
- [x] `diff(sha)` of a `save` contains the changed lines

**Verification:**
- [x] `uv run pytest tests/store/test_changes.py -q`

**Dependencies:** Task 2 (parallel to Task 3)

**Files likely touched:** `src/aise/store/workspace.py`, `src/aise/store/git.py`,
`tests/store/test_changes.py`

**Estimated scope:** S

---

## Checkpoint B: after Tasks 3–4
- [x] Acceptance criteria 1–5 and 9 of SPEC-artifact-store covered by tests
- [x] All tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 5: Trace index from Mermaid tags

**Description:** `TraceRef` (path, kind, element, line, ids) and `TraceIndex`. Extract
`%% @trace <element> -> ID, ID` from every `design/*.mmd` (element addressed as
`<diagram>:<element>`, diagram = file stem) and the defined IDs from `requirements.md`
(REQ/NFR/CON) and from `UC-n` declarations in the use-case diagram. `where(id)`,
`ids_of(path, element)` and `dangling()` (tags referencing undefined IDs).

**Acceptance criteria:**
- [x] A class diagram tagging `TaskService -> REQ-2, UC-1` makes `where("REQ-2")` return `class:TaskService` with its line
- [x] `ids_of("design/class.mmd", "TaskService") == ["REQ-2", "UC-1"]`
- [x] A tag referencing `REQ-99` (not in requirements) appears in `dangling()`; malformed tags are reported, not silently ignored

**Verification:**
- [x] `uv run pytest tests/store/test_trace.py -q`

**Dependencies:** Task 3

**Files likely touched:** `src/aise/store/trace.py`, `src/aise/store/workspace.py`,
`tests/store/test_trace.py`

**Estimated scope:** M

---

## Task 6: Code/test extractors, coverage report, cached index

**Description:** `TraceExtractor` protocol; `Workspace(…, extractors={CODE: …, TEST: …})`
uses them for `src/**` and `tests/**`, else a file-level fallback that reads `@trace -> IDs`
from any comment line (element = None). `uncovered()` returns per requirement which of
design/code/test is missing. The index is cached in `.aise/trace.json` with a fingerprint
(HEAD + working-tree status) and rebuilt when it changes.

**Acceptance criteria:**
- [x] With a fake extractor, `where("REQ-2")` includes code and test refs; without one, the fallback finds file-level tags
- [x] `uncovered()` lists REQ-3 as missing tests when only design and code reference it
- [x] A hand edit adding a tag is visible in the next `trace_index()` call; an unchanged workspace is served from the cache (extractor not called again)

**Verification:**
- [x] `uv run pytest tests/store/test_trace.py -q`

**Dependencies:** Task 5

**Files likely touched:** `src/aise/store/trace.py`, `src/aise/store/workspace.py`,
`tests/store/test_trace.py`

**Estimated scope:** M

---

## Task 7: Export and demo script

**Description:** `export(target)` copies all tracked files (no `.git/`, no `.aise/logs/`) to
`target` and writes `target/history.bundle` via `git bundle create … --all`.
`examples/store_demo.py` creates a todo workspace in a temp dir, saves requirements and a
tagged class diagram in two commits, prints `where("REQ-1")`, `uncovered()` and the history.

**Acceptance criteria:**
- [x] Exported directory contains the artefacts and `history.bundle`; `git clone history.bundle` reproduces all commits
- [x] Export into a non-empty target refuses unless it is a previous export of the same project
- [x] Demo script runs and prints the trace and the history

**Verification:**
- [x] `uv run pytest tests/store/test_export.py -q`
- [x] Manual: `uv run python examples/store_demo.py`
- [x] `uv run pytest --cov=aise.store --cov-report=term-missing` ≥ 90 % (96 %)

**Dependencies:** Tasks 1–6

**Files likely touched:** `src/aise/store/workspace.py`, `tests/store/test_export.py`,
`examples/store_demo.py`

**Estimated scope:** S

---

## Checkpoint C: module complete
- [x] All 10 acceptance criteria of SPEC-artifact-store covered by passing tests
- [x] Coverage `src/aise/store/` ≥ 90 % (96 %)
- [x] CAPABILITY-MAP updated
- [x] `python-adapter` spec written
- [ ] Human review (incl. checkpoints A and B, collected during /build auto)
