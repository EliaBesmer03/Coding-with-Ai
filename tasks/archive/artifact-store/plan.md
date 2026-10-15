# Implementation Plan: artifact-store

Module: `artifact-store` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), spec
[SPEC-artifact-store.md](../../../SPEC-artifact-store.md)). Tasks with full acceptance criteria
and verification steps: [todo.md](todo.md). Finished plans: [archive/](../).

## Carried over

- [ ] agent-core: run `uv run pytest -m live` and `examples/hello_agent.py` against a cloud
  model once the course API keys are in `.env` ([archive](../agent-core/todo.md)).

## Overview

Build the persistence and traceability layer: one git repository per developed project,
one commit per change, `requirements.md` parsed into typed models, `@trace` tags collected
into an index that answers "where is REQ-2 realised?", and an export for the submission repo.
No LLM is involved; everything is deterministic and testable with real git in `tmp_path`.

## Dependency Graph

```
Task 1  workspace create/open + save → one commit + history     (git wrapper, models)
   │
   └── Task 2  path allowlist, kind_of, delete rules, size + secret checks
          │
          ├── Task 3  requirements.md parse/render + save_requirements
          │      │
          │      └── Task 5  trace index from Mermaid + requirement IDs (where, dangling)
          │             │
          │             └── Task 6  injected code/test extractors, uncovered, cached index
          │
          ├── Task 4  uncommitted_changes, adopt_changes, diff          (parallel to 3)
          │
          └── Task 7  export + history.bundle + demo script            (needs 1–6 for demo)
```

Tasks 3 and 4 can be built in parallel after Task 2.

## Architecture Decisions

- **Thin git wrapper (`store/git.py`).** One function runs `git` with an argument list,
  `-c core.hooksPath=/dev/null`, explicit identity, `GIT_TERMINAL_PROMPT=0`, captured output,
  and raises `GitError` with stderr. Nothing else in the module calls `subprocess`.
- **Explicit branch and identity.** `git init -b main`, and every commit passes
  `-c user.name/-c user.email` for its `Author`, so results do not depend on the host's git config.
- **Commit metadata in trailers.** The reason is the commit subject; the author kind goes into
  an `Aise-Author-Kind: agent|developer` trailer, so `history()` can rebuild `Author` exactly.
- **Path checks before any filesystem access** (Task 2), in one function used by `save` and
  `read`; symlinks are resolved and compared against the resolved workspace root (macOS
  `/tmp` → `/private/tmp`).
- **Requirements format owned by one module** (`store/requirements.py`): `parse` and
  `render` live side by side and are tested as a round trip.
- **Trace index is derived data.** Cached in `.aise/trace.json` with a fingerprint
  (HEAD sha + hash of `git status --porcelain`); rebuilt when the fingerprint changes.
- **No new dependencies.** YAML front-matter is limited to `key: value` lines, parsed by hand
  (no PyYAML).

## Task List

### Phase 1: Foundation
- [x] Task 1: Workspace create/open and one commit per save
- [x] Task 2: Path allowlist and write safety

### Checkpoint A: after Tasks 1–2
- [x] Tests, `ruff`, `mypy` clean
- [x] Every path in the spec's Security section is rejected
- [ ] Review with human before continuing

### Phase 2: Artefacts and changes
- [x] Task 3: requirements.md parse/render
- [x] Task 4: Hand edits: uncommitted changes, adopt, diff

### Checkpoint B: after Tasks 3–4
- [x] Acceptance criteria 1–5 and 9 of SPEC-artifact-store covered by tests
- [ ] Review with human before continuing

### Phase 3: Traceability and export
- [x] Task 5: Trace index from Mermaid tags
- [x] Task 6: Code/test extractors, coverage report, cached index
- [x] Task 7: Export and demo script

### Checkpoint C: module complete
- [x] All 10 acceptance criteria of SPEC-artifact-store covered by passing tests
- [x] Coverage of `src/aise/store/` ≥ 90 % (96 %)
- [x] Demo script prints `where("REQ-1")` and the history
- [x] CAPABILITY-MAP updated
- [x] Next spec (`python-adapter`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Path check bypass (symlink, `..`, case, `.git` via `src/../.git`) → hook execution | High | Resolve before checking; dedicated test per bypass (Task 2); hooks disabled in every git call anyway |
| Host git config leaks in (default branch, signing, hooks, identity) | Med | `-b main`, `-c commit.gpgsign=false`, `-c core.hooksPath=/dev/null`, explicit identity per call |
| Hand-edited `requirements.md` in slightly different style | Med | Tolerant parser (whitespace, list markers), strict on IDs/fields; errors name the line |
| Round trip not stable → noisy diffs | Med | Round-trip tests on rendered and hand-written samples |
| Trace cache stale after a hand edit | Med | Fingerprint includes the working tree status, not just HEAD |
| Large workspaces make `git status` per query slow | Low | Index cached; showcases are small; measure in Task 6 |

## Open Questions

None. Decisions are recorded in [SPEC-artifact-store.md](../../../SPEC-artifact-store.md).
