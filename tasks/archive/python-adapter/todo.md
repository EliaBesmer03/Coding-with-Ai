# Tasks: python-adapter

Plan: [plan.md](plan.md) · Spec: [SPEC-python-adapter.md](../../../SPEC-python-adapter.md)
Every task also has to clear the project-wide bar: tests pass, `ruff` and `mypy --strict` clean
(run gate commands without pipes), no unrelated changes. Analysed code is never imported or
executed on the host.

---

## Task 1: Allow `pyproject.toml` in workspaces

**Description:** Extend the `artifact-store` allowlist with the root file `pyproject.toml`,
classified as `ArtifactKind.DEPLOYMENT`. Update `SPEC-artifact-store.md` (layout, allowlist)
accordingly.

**Acceptance criteria:**
- [x] `Workspace.save` accepts `pyproject.toml`; `kind_of("pyproject.toml") is DEPLOYMENT`
- [x] `src/pyproject.toml` stays CODE; `x/pyproject.toml` and `.aise/pyproject.toml` stay rejected

**Verification:**
- [x] `uv run pytest tests/store/test_paths.py -q`

**Dependencies:** None

**Files likely touched:** `src/aise/store/paths.py`, `tests/store/test_paths.py`,
`SPEC-artifact-store.md`

**Estimated scope:** XS

---

## Task 2: CodeModel and per-module structure

**Description:** Language-neutral models in `adapters/codemodel.py` (`CodeModel`,
`ModuleModel`, `ClassModel`, `Function`, `Attribute`, `Param`, `Import`, `Call`, `Relation`,
`ParseIssue`) and `adapters/python/structure.py` building them with `ast` from
`{path: text}` for files under `src/`: module name from path, imports (internal vs external),
module functions, classes (bases as written, dataclass/abstract/enum flags), class and
instance attributes (`self.x = …` / `self.x: T = …` in methods), methods (kind, params,
returns, decorators, async, visibility) and lines. Syntax errors → `ParseIssue`. Creates the
fixture project `tests/adapters/fixtures/todo/` (pyproject, `src/todo/…`, `tests/…`).

**Acceptance criteria:**
- [x] On the fixture, every class, attribute, method and function is present with the right kind, annotations, visibility and line
- [x] Imports are marked internal when they resolve to a module under `src/` (absolute and relative imports)
- [x] A syntax error yields a `ParseIssue` with its line and the other files are modelled; a fixture module with a top-level side effect (writes a file) leaves no trace on the host

**Verification:**
- [x] `uv run pytest tests/adapters/test_structure.py -q`

**Dependencies:** None

**Files likely touched:** `src/aise/adapters/{__init__,codemodel}.py`,
`src/aise/adapters/python/{__init__,structure}.py`, `tests/adapters/test_structure.py`,
`tests/adapters/fixtures/todo/**`

**Estimated scope:** M

---

## Task 3: Relations between project classes

**Description:** Cross-module resolver: map base names and annotation names to project class
qualnames via each module's imports; derive `inheritance`, `association` (attribute
annotations; `list/set/tuple/Sequence[T]` → `*`, `T | None`/`Optional[T]` → `0..1`, else `1`;
string annotations included) and `dependency` (params, returns, local `T(...)` constructions
not already an association). Only project classes count; `bases` become qualnames.

**Acceptance criteria:**
- [x] Fixture yields the expected inheritance, association (with multiplicity) and dependency relations, each with `via`
- [x] External types (`datetime`, `pydantic.BaseModel`) produce no relation; duplicate relations are merged
- [x] Forward references (`"Task"`) and `from __future__ import annotations` resolve

**Verification:**
- [x] `uv run pytest tests/adapters/test_relations.py -q`

**Dependencies:** Task 2

**Files likely touched:** `src/aise/adapters/python/structure.py` (or `resolve.py`),
`tests/adapters/test_relations.py`, fixture files

**Estimated scope:** M

---

## Task 4: Call resolution

**Description:** Collect `ast.Call`s per function/method with source text and line, and
resolve targets: `self.attr.m()` via annotated attributes or annotated `__init__` params
assigned to `self.attr`; `Cls(...)` → `Cls.__init__`; `Cls.m()`; `module.func()` via
`import module`; imported functions; local module functions. Unresolvable → `target=None`.

**Acceptance criteria:**
- [x] `self.repo.save(task)`, `Task(title)`, `util.slug(x)`, an imported function and a same-module helper resolve to project qualnames
- [x] `print()`, `getattr(obj, name)()`, calls on untyped locals keep `target=None` with their source text
- [x] The fixture's `TaskService.complete` call list matches the sequence it is meant to illustrate

**Verification:**
- [x] `uv run pytest tests/adapters/test_calls.py -q`

**Dependencies:** Task 3

**Files likely touched:** `src/aise/adapters/python/structure.py`, `tests/adapters/test_calls.py`

**Estimated scope:** M

---

## Task 5: Trace extraction

**Description:** `adapters/python/traces.py`: find `@trace -> IDs` in comments via
`tokenize`, attach each to the next `class`/`def` (skipping decorators and blank/comment
lines) or to the definition on the same line (trailing comment); qualnames within the file
(`TaskService.delete`); module-level tags → `None`. `PythonAdapter.extract` returns
`(element, line, ids)`. Integration test plugs it into `Workspace`.

**Acceptance criteria:**
- [x] Tags above a class, a decorated method and as a trailing comment get the right qualname; `"@trace -> REQ-1"` inside a string is ignored
- [x] A tag at the top of a module returns element `None`; a file that does not tokenize returns no tags instead of raising
- [x] `Workspace(extractors={CODE: adapter, TEST: adapter})`: `where("REQ-n")` lists code and test qualnames, `uncovered()` reflects them

**Verification:**
- [x] `uv run pytest tests/adapters/test_traces.py -q`

**Dependencies:** Task 2 (and artifact-store)

**Files likely touched:** `src/aise/adapters/python/{traces,__init__}.py`,
`tests/adapters/test_traces.py`

**Estimated scope:** S

---

## Checkpoint A: after Tasks 1–5
- [x] Acceptance criteria 1–5 and 11 covered by tests
- [x] All tests pass, `ruff` + `mypy` clean
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 6: Sandbox wrapper

**Description:** `adapters/sandbox.py`: `Sandbox` around the `docker` CLI via
`asyncio.create_subprocess_exec`. `ensure_available()` (`docker info`) →
`SandboxUnavailableError` telling the developer to start Docker Desktop. `build(context,
dockerfile, tag)` and `run(image, command, mounts, limits, network=False)` with `Limits`
(memory, cpus, pids, timeout) and `Mount` (host path, container path, read_only) producing
`--rm --network none --memory … --cpus … --pids-limit … --cap-drop ALL --security-opt
no-new-privileges --user 1000:1000 --read-only --tmpfs /tmp` and a container name; on timeout
the container is killed (`docker kill <name>`). Output tails capped. Register marker `docker`;
`addopts = -m 'not live and not docker'`.

**Acceptance criteria:**
- [x] The exact argument list for a run with limits and two mounts is asserted in a unit test (no Docker needed)
- [x] Missing daemon / missing `docker` binary → `SandboxUnavailableError` with "Docker Desktop" in the message (tested with a fake binary)
- [x] `-m docker`: a container that sleeps past the timeout is killed and reported, none left running; network is blocked by default

**Verification:**
- [x] `uv run pytest tests/adapters/test_sandbox.py -q`
- [x] With Docker running: `uv run pytest -m docker tests/adapters/test_sandbox.py -q`

**Dependencies:** None

**Files likely touched:** `src/aise/adapters/sandbox.py`, `tests/adapters/test_sandbox.py`,
`pyproject.toml`

**Estimated scope:** M

---

## Task 7: Result parsing and node-id validation

**Description:** Pure functions in `adapters/python/testing.py`: parse JUnit XML (xunit1:
`file`, `line`, `classname`, `name`, `time`, failure/error/skipped with message and text)
into `TestCase`s with nodeids; parse coverage JSON into `{workspace path: ratio}`; truncate
message/details; reject files > 5 MB or containing a DOCTYPE; drop paths outside the
workspace. `validate_nodeids(select)`.

**Acceptance criteria:**
- [x] Recorded JUnit + coverage files from a real pytest run parse into the expected `TestCase`s and coverage
- [x] Oversized file, DOCTYPE/entity file and absolute or `..` paths are rejected or dropped without crashing
- [x] `validate_nodeids` accepts `tests/test_x.py::test_y[param-1]` and rejects `--co`, `../x.py`, `tests/x.py; rm -rf`

**Verification:**
- [x] `uv run pytest tests/adapters/test_report_parsing.py -q`

**Dependencies:** None (types from Task 2's package)

**Files likely touched:** `src/aise/adapters/{base}.py`, `src/aise/adapters/python/testing.py`,
`tests/adapters/test_report_parsing.py`, `tests/adapters/fixtures/reports/**`

**Estimated scope:** M

---

## Task 8: run_tests

**Description:** `PythonAdapter.run_tests(root, select, timeout_s)`: read dependencies from
`pyproject.toml`, build/reuse `aise-test/<slug>:<hash>` (python:3.12-slim + deps + pytest +
pytest-cov), run pytest in the sandbox with `/work` read-only and `/out` writable
(`--junitxml=/out/junit.xml -o junit_family=xunit1 --cov=/work/src --cov-report=json:/out/coverage.json -p no:cacheprovider`),
parse results with Task 7, map exit codes (0 passed, 1 failed, 2–5 error) and timeout to
`status`, keep the last 8 KB of output.

**Acceptance criteria:**
- [x] Docker-free unit test: the build and run commands for the fixture are as specified (fake sandbox)
- [x] `-m docker`: fixture passes; with an injected bug the relevant test is `failed` with the assertion in `message`; `select` re-runs only that test
- [x] `-m docker`: a test writing to `/work` fails and the workspace is unchanged; a test opening a socket fails

**Verification:**
- [x] `uv run pytest tests/adapters/test_run_tests.py -q`
- [x] With Docker running: `uv run pytest -m docker -q`

**Dependencies:** Tasks 6, 7

**Files likely touched:** `src/aise/adapters/python/{testing,__init__}.py`,
`tests/adapters/test_run_tests.py`

**Estimated scope:** M

---

## Checkpoint B: after Tasks 6–8
- [x] Unit tests for commands and parsing pass without Docker
- [x] With Docker Desktop running: `uv run pytest -m docker` passes (AC 6–9; 6 tests, Docker 29.2.1)
- [ ] Review with human before proceeding (collected for the end of /build auto)

---

## Task 9: Dockerfile template, smoke run, demo script

**Description:** `dockerfile_template(ProjectSpec(entrypoint, port, python))`: slim base,
non-root user, deps from `pyproject.toml`, `src/` copied, `CMD`/`EXPOSE` from the spec,
comments for the deployment agent. `-m docker` smoke test builds it for the fixture and runs
it (CLI exit 0). `examples/adapter_demo.py` prints the fixture's classes/relations and, if
Docker is available, the test report before and after an injected bug (otherwise says so).

**Acceptance criteria:**
- [x] Template for a CLI and for a web entrypoint contains the expected `USER`, `CMD`, `EXPOSE` lines (unit test)
- [x] `-m docker`: the template builds and the fixture app runs with exit code 0
- [x] Demo script runs with and without Docker and says which part it skipped

**Verification:**
- [x] `uv run pytest tests/adapters/test_templates.py -q`
- [x] Manual: `uv run python examples/adapter_demo.py`
- [x] `uv run pytest --cov=aise.adapters --cov-report=term-missing` ≥ 90 % (97 %)

**Dependencies:** Task 8

**Files likely touched:** `src/aise/adapters/python/templates.py`,
`tests/adapters/test_templates.py`, `examples/adapter_demo.py`

**Estimated scope:** S

---

## Checkpoint C: module complete
- [x] All 11 acceptance criteria covered by passing tests (Docker ones with the daemon running)
- [x] Coverage `src/aise/adapters/` ≥ 90 % in the default run (97 %)
- [x] CAPABILITY-MAP updated
- [x] `workflow` spec written
- [ ] Human review (incl. checkpoints A and B, collected during /build auto)
