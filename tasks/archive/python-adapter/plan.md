# Implementation Plan: python-adapter

Module: `python-adapter` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), spec
[SPEC-python-adapter.md](../../../SPEC-python-adapter.md)). Tasks with full acceptance criteria
and verification steps: [todo.md](todo.md). Finished plans: [archive/](../).

## Carried over

- [ ] agent-core: live tests and `examples/hello_agent.py` against a cloud model once the
  course API keys are in `.env` ([archive](../agent-core/todo.md)).
- [ ] artifact-store: human review of checkpoints A–C, esp. `paths.py`, `requirements.py`,
  `trace.py` ([archive](../artifact-store/todo.md)).

## Overview

Build the language layer: `ast`-based `CodeModel` (structure, relations, calls), a
`tokenize`-based trace extractor for the store, a locked-down Docker sandbox that runs the
generated project's pytest suite and reports per-test results and coverage, and a Dockerfile
template for deployment. Everything is deterministic; generated code is never executed on
the host.

**Docker is required for Tasks 6–8's Docker tests** (Docker Desktop is currently not
running). Their unit tests (command construction, result parsing) run without it; the
`-m docker` verification waits for the daemon and is listed explicitly at Checkpoint C.

## Dependency Graph

```
Task 1  store: allow pyproject.toml                                   (artifact-store)
Task 2  CodeModel types + modules/imports/functions/classes/attributes/methods
   │        (fixture project tests/adapters/fixtures/todo created here)
   ├── Task 3  relations: inheritance, association + multiplicity, dependency
   ├── Task 4  call resolution
   └── Task 5  trace extraction (tokenize) + Workspace integration
Task 6  Sandbox: docker CLI wrapper, availability, limits, timeout, build/run
   └── Task 7  test results: JUnit + coverage parsing (hostile input), node-id validation
          └── Task 8  run_tests: test image per dependency set, select, report
                 └── Task 9  Dockerfile template, smoke run, demo script
```

Tasks 2–5 (structure) and 6–8 (sandbox) are independent chains → the two of you can split
them. Task 1 is independent of everything.

## Architecture Decisions

- **One `ast` pass per module, a second pass across modules.** Per-module extraction builds
  `ModuleModel`s with unresolved names; a resolver then maps names to project qualnames using
  each module's imports (relations and calls need the whole project).
- **Annotations kept as source text** (`ast.unparse`) and parsed again only to find project
  classes inside them (`list[Task]`, `Task | None`, `Optional["Task"]`).
- **`tokenize` for tags**, `ast` for the definition lines → `@trace` in strings is ignored,
  decorators and trailing comments are handled.
- **Docker through the CLI** (`asyncio.create_subprocess_exec`, argument lists), no Docker SDK
  dependency. All flags in one place (`Limits`, `Mount`) so tests can assert the exact command.
- **Two images:** a test image per dependency hash (`aise-test/<slug>:<hash>`, network only at
  build time) and the project's own deploy image (Task 9).
- **Result files are parsed defensively** (size caps, no DOCTYPE, path normalisation) in a
  pure function tested with recorded and hostile files, independent of Docker.
- **Default test run stays Docker-free:** marker `docker`, `addopts = -m 'not live and not docker'`.

## Task List

### Phase 1: Structure (no Docker)
- [x] Task 1: Allow `pyproject.toml` in workspaces
- [x] Task 2: CodeModel and per-module structure
- [x] Task 3: Relations between project classes
- [x] Task 4: Call resolution
- [x] Task 5: Trace extraction

### Checkpoint A: after Tasks 1–5
- [x] Acceptance criteria 1–5 and 11 covered by tests; `ruff`, `mypy --strict` clean
- [x] `Workspace` with the Python extractor: `where("REQ-n")` returns code and test elements
- [ ] Review with human before continuing

### Phase 2: Sandbox and tests
- [x] Task 6: Sandbox wrapper
- [x] Task 7: Result parsing and node-id validation
- [x] Task 8: run_tests

### Checkpoint B: after Tasks 6–8
- [x] Unit tests for command construction and parsing pass without Docker
- [x] With Docker Desktop running: `uv run pytest -m docker` (AC 6–9)
- [ ] Review with human before continuing

### Phase 3: Deployment and closing
- [x] Task 9: Dockerfile template, smoke run, demo script

### Checkpoint C: module complete
- [x] All 11 acceptance criteria of SPEC-python-adapter covered by passing tests (Docker ones with the daemon running)
- [x] Coverage of `src/aise/adapters/` ≥ 90 % in the default (Docker-free) run (97 %)
- [x] CAPABILITY-MAP updated
- [x] Next spec (`workflow`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Docker Desktop not running during development | High | Docker-free unit tests for every command and parser; `-m docker` run listed as an explicit checkpoint item, not silently skipped |
| Sandbox escape or host damage by generated tests | High | `--network none`, read-only workspace, `--cap-drop ALL`, non-root, pid/mem/cpu limits, `--rm`, host-side kill on timeout; tests for network block, read-only, timeout |
| Hostile result files (huge XML, entity expansion, odd paths) | Med | 5 MB caps, reject DOCTYPE, normalise paths; dedicated hostile-input tests |
| Call/relation resolution too clever or wrong | Med | Best effort with documented limits; unresolved → `target=None` instead of guessing; fixture covers each supported pattern |
| First image pull/build slow or offline | Med | Image cached per dependency hash; clear progress/error; pre-pull step decided in spec |
| `ast` differences across Python versions | Low | Host runs 3.13; fixtures use 3.12-compatible syntax; generated projects target 3.12 |

## Open Questions

None. Decisions are recorded in [SPEC-python-adapter.md](../../../SPEC-python-adapter.md).
