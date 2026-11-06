# Spec: python-adapter

Module id: `python-adapter` · Depends on: — · Package: `src/aise/adapters/`
Inherits stack, commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Everything that depends on the **target language** of a developed project lives behind one
interface, `LanguageAdapter`, and this module implements it for Python. Phase modules stay
language-neutral; a later TypeScript adapter would only add a sibling package.

The adapter does four jobs, all deterministic (no LLM):

1. **Read code structure** with `ast` into a language-neutral `CodeModel`: modules, imports,
   classes, attributes, methods, functions, inheritance, associations and calls. This is the
   ground truth for drift detection against class, sequence and component diagrams (P7, C2)
   and for "the code visibly follows the design" (C5).
2. **Extract `@trace` tags** from code and tests and attach them to the next definition
   (implements `artifact-store`'s `TraceExtractor` without importing it).
3. **Run the project's tests in a Docker sandbox** and return a structured report: per test
   outcome, failure message, file and line, plus line coverage per file (P5, C7: "a test fails
   on an injected bug").
4. **Provide deployment building blocks**: a Dockerfile template for Python projects and a
   sandbox to build an image and smoke-run it (P6).

**Consumers:** `codegen` (structure check after generation), `testing` (run, re-run failed),
`deployment` (template, build, smoke run), `maintenance` (structure for drift),
`workflow` (wires the trace extractor into `Workspace`).

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Sandbox | Generated code runs **only in Docker**: no network during tests, CPU/memory/pid limits, timeout, read-only project mount. Without a running daemon, `run_tests` raises typed `TestExecutionError(stage="daemon")` ("start Docker Desktop"); **no host fallback**. |
| Dependencies of generated projects | Standard **`pyproject.toml` in the workspace root** (`[project] dependencies` and `[tool.aise]` runtime metadata). P4 owns it as kind `CODE`; P6 reads the validated contract. |
| Structure depth | **Full**: modules + imports, module-level functions, classes, attributes, methods, inheritance, type-hint associations, calls. |
| Test results | pytest's built-in **JUnit XML** (`junit_family=xunit1`, has file/line), coverage via **pytest-cov JSON**; both installed only inside the test image. No new host dependency. |

## Code Model (language-neutral, Pydantic)

```python
class Import(BaseModel):
    module: str                      # "todo.repository" or "fastapi"
    names: list[str]                 # ["TaskRepository"]; [] for "import x"
    internal: bool                   # module belongs to this project (under src/)
    line: int

class Param(BaseModel):
    name: str
    annotation: str | None           # source text of the hint, e.g. "list[Task]"

class Call(BaseModel):
    expression: str                  # source text, e.g. "self.repo.save(task)"
    target: str | None               # resolved "TaskRepository.save", "todo.util.slug", or None
    line: int

class Function(BaseModel):           # module-level function or method
    name: str
    qualname: str                    # "TaskService.complete"
    params: list[Param]
    returns: str | None
    decorators: list[str]
    kind: Literal["function", "method", "staticmethod", "classmethod", "property"]
    visibility: Literal["public", "protected", "private"]   # name, _name, __name
    is_async: bool
    calls: list[Call]
    line: int

class Attribute(BaseModel):
    name: str
    annotation: str | None
    scope: Literal["class", "instance"]                      # class body vs self.x in methods
    visibility: Literal["public", "protected", "private"]
    line: int

class Relation(BaseModel):
    kind: Literal["inheritance", "association", "dependency"]
    source: str                      # class qualname
    target: str                      # project class qualname
    via: str                         # "base", "attribute tasks: list[Task]", "param repo", ...
    multiplicity: Literal["1", "0..1", "*"] | None

class ClassModel(BaseModel):
    name: str
    qualname: str                    # "todo.service.TaskService"
    module: str
    bases: list[str]                 # resolved to project qualnames when possible
    is_dataclass: bool
    is_abstract: bool
    is_enum: bool
    attributes: list[Attribute]
    methods: list[Function]
    line: int

class ModuleModel(BaseModel):
    path: str                        # workspace-relative, "src/todo/service.py"
    name: str                        # "todo.service"
    imports: list[Import]
    functions: list[Function]
    classes: list[ClassModel]

class CodeModel(BaseModel):
    modules: list[ModuleModel]
    relations: list[Relation]        # derived across modules
    issues: list[ParseIssue]         # files that could not be parsed (path, line, message)

    def find_class(self, name: str) -> ClassModel | None: ...   # by name or qualname
```

**Call resolution (best effort, documented limits):** `self.x.m()` resolves when `x` is an
annotated attribute or assigned from an annotated `__init__` parameter; `Cls()` / `Cls.m()`
resolve for project classes in scope via imports; `module.func()` and imported functions
resolve to their qualname. Everything else keeps `target=None` with the source text, so
the LLM or the developer still sees it. Dynamic dispatch, `getattr`, and callables passed
around are out of scope.

**Associations:** an attribute annotated with a project class gives `association`
(`list[T]`/`set[T]`/`dict[..., T]` → `*`, `T | None`/`Optional[T]` → `0..1`, else `1`);
a project class appearing only in parameters, returns or local constructor calls gives
`dependency`.

## Public Interface (contract for consumers)

```python
# aise.adapters
class LanguageAdapter(Protocol):
    language: str                                            # "python"
    def code_model(self, files: Mapping[str, str]) -> CodeModel: ...
    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]: ...
    async def run_tests(self, root: Path, select: list[str] | None = None,
                        timeout_s: float = 300, *,
                        branch_coverage: bool = False) -> TestReport: ...
    def dockerfile_template(self, project: ProjectSpec) -> str: ...

class TestExecutionError(AdapterError):                  # additive P5 boundary
    stage: Literal["daemon", "image_build", "container_run", "report_parse"]
    safe_message: str

class TestCase(BaseModel):
    nodeid: str                      # "tests/test_tasks.py::test_add_task"
    file: str
    line: int | None
    outcome: Literal["passed", "failed", "error", "skipped"]
    duration_s: float
    message: str | None              # assertion message / exception, truncated to 4 KB
    details: str | None              # traceback, truncated to 16 KB

class FileCoverage(BaseModel):
    line_rate: float
    branch_rate: float | None = None
    statements_covered: int
    statements_total: int
    branches_covered: int | None = None
    branches_total: int | None = None
    missing_lines: list[int] = []
    missing_branches: list[str] = []

class TestReport(BaseModel):
    status: Literal["passed", "failed", "error", "timeout"]  # error = could not collect/run
    tests: list[TestCase]
    coverage: dict[str, float]       # workspace-relative file → line coverage 0..1
    duration_s: float
    output_tail: str                 # last 8 KB of pytest output for the UI / LLM
    coverage_details: dict[str, FileCoverage] = {}  # additive count-backed evidence
    def failed(self) -> list[TestCase]: ...

class ProjectSpec(BaseModel):
    entrypoint: list[str]
    port: int | None = None
    dependencies: list[str] = []
    python: str = "3.12"
    required_env: list[str] = []       # names only, never secret values

# aise.adapters.sandbox (generic, used by python adapter and deployment)
class Sandbox:
    def __init__(self, docker: str = "docker") -> None: ...
    async def ensure_available(self) -> None: ...            # raises SandboxUnavailableError
    async def build(self, context: Path, dockerfile: str, tag: str) -> BuildResult: ...
    async def run(self, image: str, command: list[str], mounts: list[Mount],
                  limits: Limits, network: bool = False) -> RunResult: ...

class PythonAdapter(LanguageAdapter): ...                   # aise.adapters.python
```

`code_model` takes file contents (not paths) so callers can analyse uncommitted text, and it
**never imports or executes** the analysed code.

Errors: `AdapterError` (base), `SandboxUnavailableError`, `SandboxError` (build/run failed,
with output tail), `TestRunTimeout` is reported as `TestReport.status == "timeout"`, not raised.
For the public `LanguageAdapter.run_tests` boundary, P5 adds `TestExecutionError`: the Python
adapter catches lower-level exceptions at the exact operation site and re-raises one typed,
sanitized stage (`daemon`, `image_build`, `container_run` or `report_parse`). Consumers never
infer a stage by parsing exception text. Direct `Sandbox` consumers retain the existing errors.
This additive provider contract is proposed and approved together with `SPEC-testing.md`.

## Trace extraction (implements `TraceExtractor`)

| Source | Element |
|---|---|
| `# @trace -> REQ-2` on the line(s) above a `class`/`def` (decorators in between allowed) | qualname within the file: `TaskService`, `TaskService.delete`, `test_add_task` |
| trailing `def delete(self):  # @trace -> REQ-3` | same definition |
| tag at module level not followed by a definition (e.g. first lines) | `None` (module-level) |

Tags are read from comments via `tokenize`, so `"@trace"` inside strings is ignored.

## Test sandbox (P5)

- **Image per dependency set:** `aise-test/<slug>:<hash of pyproject dependencies>`, built from
  `python:3.12-slim` with the project's dependencies + `pytest` + `pytest-cov` (network only
  during this build). Rebuilt when the dependencies change; cached otherwise.
- **Run:** `docker run --rm --network none --memory 1g --cpus 2 --pids-limit 256
  --cap-drop ALL --security-opt no-new-privileges --user 1000:1000 --read-only
  --tmpfs /tmp` with the workspace mounted **read-only** at `/work` and an empty writable
  `/out` for JUnit/coverage files; `PYTHONPATH=/work/src`; `-p no:cacheprovider`.
- **Timeout:** host-side; on expiry the container is killed and the report says `timeout`.
- **Result files are untrusted** (written by generated code): size cap 5 MB, XML with a
  DOCTYPE is rejected, JSON parsed with size cap; paths in reports are normalised to
  workspace-relative and dropped if they point elsewhere.
- **Select:** `select=["tests/test_x.py::test_y"]` re-runs only those (after a fix, P5).
  Node ids are validated (`^tests/[\w/.-]+\.py(::[\w\[\]-]+)*$`) before they reach the
  command line.

## Deployment building blocks (P6)

- `dockerfile_template(ProjectSpec(entrypoint=[...], port=None, dependencies=[...],
  python="3.12", required_env=[...]))` returns a commented, non-root, slim Dockerfile the deployment agent adapts
  and saves to `deploy/Dockerfile`. `entrypoint` is an argument list (exec-form `CMD`), and
  dependencies are installed explicitly (no `pip install .`, so no build backend is needed);
  every instruction uses exec form.
- `Sandbox.build` + `Sandbox.run(network=True, port=…)` let the deployment module verify that
  the generated artefacts actually build and start (smoke test), with the same limits.

## Changes to other modules

- `artifact-store`: `pyproject.toml` in the workspace root is kind `CODE`, because P4 owns
  dependencies and runtime metadata; code changes correctly stale P5/P6.

## Acceptance Criteria

1. `code_model` on a fixture project returns modules, imports (internal vs external),
   module functions, classes with attributes (class and instance, annotations, visibility),
   methods (kind, params, returns, decorators, async), bases and line numbers.
2. Relations: inheritance, association with multiplicity from attribute annotations, and
   dependency from parameters/returns/local construction, only between project classes.
3. Calls: `self.repo.save()`, `Task(...)`, `util.slug()` and an imported function resolve to
   qualnames; an unresolvable call keeps `target=None` and its source text.
4. A file with a syntax error yields a `ParseIssue` with its line; the other files are still
   modelled. Analysed code is never imported or executed (a fixture with a top-level
   side effect proves it).
5. `extract` attaches tags to the next definition (also across decorators and for trailing
   comments), ignores `@trace` in strings, and returns module-level tags with element `None`;
   plugged into `Workspace` it makes `where("REQ-n")` return code and test elements.
6. `run_tests` on a fixture project in Docker returns per-test outcomes, failure message with
   file and line, coverage per file, and `status`; an injected bug flips the relevant test to
   `failed` and its message names the assertion (C7 demo path).
7. `select` re-runs only the given tests; invalid node ids are rejected before Docker runs.
8. Sandbox limits: a test that opens a network connection fails; one that sleeps past the
   timeout yields `status="timeout"` and no container is left running; the workspace is
   unchanged after a run that tries to write to it.
9. Without a Docker daemon, `run_tests` raises `TestExecutionError(stage="daemon")` whose safe
   message tells the developer to start Docker; nothing is executed on the host. The underlying
   `Sandbox.ensure_available` continues to raise `SandboxUnavailableError` for direct consumers.
10. `run_tests` maps daemon, image-build, container-run and report-parse failures to the matching
    typed `TestExecutionError.stage` at the operation site; messages are bounded/sanitized and no
    consumer parses exception strings to classify them.
11. `dockerfile_template` produces a Dockerfile that builds and starts a fixture app
    (smoke run returns exit 0 / answers on its port).
12. `pyproject.toml` is accepted by `Workspace.save` and classified as `CODE`.

## Project Structure

```
src/aise/adapters/
├── __init__.py          → LanguageAdapter protocol, TestReport/TestCase, CodeModel re-exports
├── base.py              → LanguageAdapter, TestReport, TestCase, ProjectSpec
├── codemodel.py         → CodeModel and its parts (language-neutral)
├── sandbox.py           → Sandbox (docker CLI wrapper), limits, mounts, errors
└── python/
    ├── __init__.py      → PythonAdapter
    ├── structure.py     → ast → CodeModel (incl. call and relation resolution)
    ├── traces.py        → tokenize-based @trace extraction
    ├── testing.py       → test image, pytest run, JUnit/coverage parsing
    └── templates.py     → Dockerfile templates
tests/adapters/
├── fixtures/todo/       → small Python project (pyproject, src/, tests/) used by all tests
├── test_structure.py, test_relations.py, test_calls.py, test_traces.py
├── test_report_parsing.py   → JUnit/coverage parsing from recorded files (no Docker)
└── test_sandbox.py          → marker `docker`
```

## Testing Strategy (module-specific)

- **Unit (default run, no Docker):** structure, relations, calls, traces on fixture sources;
  JUnit/coverage parsing on recorded result files, including hostile ones (oversized, DOCTYPE,
  paths outside the workspace); docker command construction (argument list, limits, mounts).
- **Docker tests (`-m docker`):** real build and run against the fixture project: pass/fail,
  injected bug, select, timeout, network blocked, read-only workspace, smoke run of the
  Dockerfile template. Skipped with a clear reason when no daemon is reachable;
  `addopts` becomes `-m 'not live and not docker'`.
- Coverage of `src/aise/adapters/` ≥ 90 % from the default run (Docker paths covered by the
  command-construction and parsing tests).

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** analyse code with `ast`/`tokenize` only; build every docker command as an
  argument list; treat container output and result files as untrusted.
- **Ask first:** loosening sandbox limits or enabling network during tests; changing the
  `CodeModel` shape (maintenance and the design agents depend on it).
- **Never:** import, exec or `runpy` analysed code on the host; fall back to running tests
  on the host; mount anything but the workspace (read-only) and an empty output directory.

## Success Criteria

- All acceptance criteria covered by passing tests (Docker ones with the daemon running);
  `ruff`, `mypy --strict` clean.
- A demo script prints the class/relation summary of the fixture project and, with Docker
  running, a test report before and after an injected bug.

## Decisions on former open questions (2026-10-15)

1. **Base image pull:** the adapter pulls/builds on first use and reports progress; a later
   setup step (`aise doctor` or similar, outside this module) pre-pulls `python:3.12-slim`
   so the demo does not wait for it.
2. **Mutation testing** is not part of this module; the `testing` module decides later
   whether to run `mutmut` inside the same sandbox.

## Open Questions

None.
