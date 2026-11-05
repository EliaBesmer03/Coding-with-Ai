# Spec: codegen (P4)

Status: **approved** (2026-11-05)

Module id: `codegen` · Depends on: `design`, `python-adapter` (and through `design` on
`workflow`, `artifact-store` and `agent-core`) · Package: `src/aise/phases/codegen/`
Inherits stack, commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Generate a complete, readable Python application from the **approved requirements and the
approved `DesignModel`**. The generated code must visibly implement the classes, operations,
relations, interactions and component boundaries of the design. It must not be generated
directly from the initial project description.

The developer remains in control:

- an initial draft is committed once and enters `in_review`;
- every artefact is visible and editable in the web interface;
- questions about the code change nothing;
- requested revisions are shown as proposals with before/after files and impact before they
  can be accepted;
- only the developer approves the code phase.

This module is the main evidence for:

- **P4 / C1:** approved design, not the initial prompt, drives generated code;
- **C4:** planner, writer and reviewer agents have separate responsibilities and communicate
  through typed models;
- **C5:** requirements and design elements are traceable into concrete classes and methods;
- **C7:** generated code is structurally complete, type-annotated, free of placeholders and
  checked deterministically before it is saved;
- **P5–P7 foundation:** testing, deployment and maintenance consume the runtime metadata,
  source files and design-to-code alignment produced here.

## Scope

### In scope

- Python 3.12 application code under `src/<package>/`, including text resources required by
  the application (templates, static files, SQL, configuration defaults).
- A deterministic `pyproject.toml` containing project metadata, dependencies, optional CLI
  scripts and the runtime contract consumed by P6.
- A deterministic generated-project `README.md` describing the entrypoint, required
  environment variables, component/module mapping and known warnings.
- Initial generation, code discussion, hash-safe revision proposals and deterministic
  design-to-code checks.
- Trace tags from requirements, use cases and design elements to generated definitions.

### Out of scope

- Tests and test fixtures (`tests/**`): P5 owns them.
- Dockerfiles, compose files and deployment scripts (`deploy/**`): P6 owns them.
- Executing or importing generated code on the host.
- Behavioural correctness proven by running tests: P5 provides that proof.
- Bidirectional design/code repair after arbitrary hand edits: P7 owns the repair workflow;
  P4 provides the comparison primitives it uses.
- Languages other than Python.

## Tech Stack

The project-wide stack remains unchanged. Module-specific use:

| Concern | Choice |
|---|---|
| Agent roles | `AgentRunner` with typed Pydantic outputs; `reasoning` for planning/review/discussion, `coding` for source generation and repair |
| Source of truth | `RequirementsDoc` + approved `DesignModel` + its decision log |
| Static analysis | `LanguageAdapter.code_model()`; Python implementation uses `ast` and never imports generated code |
| Persistence | `Workspace.save()`; one atomic git commit per accepted generation or revision |
| Revision safety | Full-file edits with expected SHA-256 hashes; revalidated against current code and current design at accept time |
| Project metadata | Deterministically rendered `pyproject.toml`; agents never write TOML directly |
| Runtime contract | `[tool.aise]` table in `pyproject.toml`, parsed by `codegen` and consumed by P6 |

## Commands

```bash
# focused module tests
uv run pytest tests/phases/codegen -q

# P4 workflow and web integration
uv run pytest tests/phases/codegen tests/web/test_codegen_story.py -q

# real-model evaluation; ask before running because it consumes course API quota
uv run pytest -m live tests/phases/codegen/test_eval.py -q

# project-wide gates
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy src

# manual browser verification
uv run aise serve
```

## Inputs and Artefacts

### Required inputs

P4 reads only committed project artefacts and workflow state:

1. `requirements.md` through `Workspace.requirements()`;
2. `design/design.json` through `design.load_model()`;
3. the design decision log contained in the model;
4. current `src/**`, `pyproject.toml` and `README.md` only when revising existing code;
5. the code-phase conversation for the developer's code-specific instructions.

The initial workspace description is deliberately not passed to code-generation agents. Any
fact needed to implement the system must already be represented by requirements, design or a
design decision. If an essential decision is missing, P4 reports the exact design gap and
refuses to generate instead of guessing.

### Produced artefacts

```text
<workspace>/
├── src/<package>/
│   ├── __init__.py
│   ├── ... Python modules derived from classes/components/sequences
│   └── ... optional templates/static/SQL resources required by the design
├── pyproject.toml       # deterministic project + runtime metadata
└── README.md            # deterministic generated-project overview
```

The initial draft saves all produced artefacts in **one commit**. A draft refuses to overwrite
an existing non-placeholder source tree; an existing project is changed through `revise` and
its proposal flow instead.

## Architecture Decisions

| Topic | Decision |
|---|---|
| Generation model | **Plan → generate by component → deterministic checks → reviewer → one targeted repair → checks → save.** No unbounded autonomous loop. |
| Agent writes | Agents return typed plans, files, findings or edits. They never access the filesystem and never call `Workspace.save` themselves. |
| Generation unit | One internal design component per unit, generated after the components it depends on. Public contracts of dependencies are passed to consumers; dependency internals are not. |
| Cyclic components | A cycle in `Component.depends_on` is an error in the approved design. P4 names the cycle and asks the developer to repair the design. |
| Configuration | `pyproject.toml` and `README.md` are rendered by deterministic Python from a validated `CodePlan`; no model-written TOML. |
| External dependencies | Standard library first. Every third-party dependency needs a short justification tied to a component technology or design decision. Git/path/URL dependencies are refused. |
| Initial generation | A clean initial draft is committed and reviewed through the normal phase gate. Remaining error findings block the commit; warnings are committed and shown. |
| Revisions | Full-file `add`/`replace`/`delete` edits with expected content hashes become a proposal. Accept re-applies them to current files and re-runs every check. |
| Code execution | P4 performs parsing and static analysis only. Generated code is not imported or executed on the host; P5 runs it in Docker. |
| Repair budget | At most one repair call per affected generation unit after deterministic and reviewer findings. Failures remain visible; they are never silently retried until something passes. |
| `pyproject.toml` ownership | P4 owns it because dependency and runtime changes affect code, tests and deployment. Its `ArtifactKind` changes from `DEPLOYMENT` to `CODE`, so downstream stale propagation is correct. |

## Agent Workflow

### Roles

| Agent | Model role | Responsibility |
|---|---|---|
| `code-planner` | `reasoning` | Map the approved design to package, components, modules, files, dependencies, runtime and trace targets. Produces no source code. |
| `code-writer` | `coding` | Generate one validated component unit at a time from its plan, design slice and dependency contracts. |
| `code-reviewer` | `reasoning` | Find semantic omissions that static checks cannot: unmet acceptance conditions, misplaced responsibilities, weak boundary validation, incomplete error handling or placeholder behaviour. Produces findings, not code. |
| `code-editor` | `coding` | Produce hash-guarded file edits for a requested revision or for the one permitted repair pass. |
| `code-discuss` | `reasoning` | Explain current code, design mappings, trade-offs and alternatives without changing files. |

### Initial draft

1. Load requirements and design and run the existing design checks. Any design error stops P4
   with an actionable message naming the element and rule.
2. `code-planner` produces `CodePlan`.
3. `check_plan` validates paths, coverage, component order, runtime and dependencies. Planner
   errors are returned once to `code-planner`; a second invalid plan fails the phase.
4. Generate internal components in dependency order. `code-writer` receives:
   - the complete requirements and relevant acceptance criteria;
   - the relevant design classes, relations, sequences, component and decisions;
   - its `GenerationUnit`;
   - only the public `CodeContract`s of dependencies already generated.
5. Deterministically render `pyproject.toml` and `README.md` from the plan.
6. Build a `CodeModel` from the in-memory source files and run all deterministic code checks.
7. `code-reviewer` reviews each component using its source plus the global plan and check
   summary. Findings are deduplicated with deterministic findings.
8. Each component with an error gets exactly one `code-editor` repair call. Rebuild the
   `CodeModel` and rerun all checks globally.
9. Any remaining error aborts without an artefact commit. Remaining warnings are listed in the
   phase summary. A clean or warning-only result is saved in one commit and enters review.

### Revision

`revise(ctx, instruction)` receives the approved design, current source, `CodeModel`, trace
coverage and the developer's instruction.

- If the requested change contradicts or extends the approved design, P4 creates no code
  proposal and tells the developer which requirement or design element must change first.
- Otherwise `code-editor` returns `FileEdit`s. They apply to an in-memory copy, every check and
  the reviewer run, and at most one repair call is allowed.
- A valid result becomes one proposal containing the explanation, design/requirement impact,
  warnings and one before/after diff per changed file. No artefact is committed yet.
- `accept` checks the current design fingerprint and every expected file hash, applies all
  edits atomically, reruns checks and commits once. A changed file or design causes a clear
  refusal instead of an overwrite.
- `discard` leaves every artefact unchanged.

### Discussion

`discuss(ctx, message)` gets the approved requirements, design decisions, current code model,
trace references and only the source files relevant to the question. It may explain why code
exists, where a requirement is realised, or what alternatives were rejected. It never returns
edits and never creates a commit.

## Typed Models and Public Interface

The following contracts are owned by `codegen`. P5/P6/P7 may import them through
`aise.phases.codegen`, never from internal modules.

```python
class Dependency(BaseModel):
    requirement: str                 # validated PEP 508 requirement, registry packages only
    reason: str                      # why it is needed
    design_refs: list[str] = []      # D-n, component:Name, CON-n, ...


class RuntimeSpec(BaseModel):
    entrypoint: list[str]             # exec form; no shell string
    port: int | None = None
    required_env: list[str] = []      # names only, never values


class PlannedFile(BaseModel):
    path: str                         # src/<package>/..., validated before use
    component: str
    purpose: str
    kind: Literal["python", "resource"]
    design_elements: list[str] = []   # class:Task, component:Domain, ...
    requirements: list[str] = []
    use_cases: list[str] = []


class GenerationUnit(BaseModel):
    component: str
    depends_on: list[str] = []
    files: list[PlannedFile]


class CodePlan(BaseModel):
    package: str
    project_name: str
    version: str = "0.1.0"
    dependencies: list[Dependency] = []
    runtime: RuntimeSpec
    script_name: str | None = None
    script_callable: str | None = None
    units: list[GenerationUnit]


class CodeContract(BaseModel):
    component: str
    modules: list[str]
    classes: list[str]
    public_functions: list[str]


class GeneratedFile(BaseModel):
    path: str
    content: str


class CodeFinding(BaseModel):
    rule: str
    severity: Literal["error", "warning"]
    message: str
    path: str | None = None
    element: str | None = None
    design_ref: str | None = None


class AddFile(BaseModel):
    op: Literal["add"] = "add"
    path: str
    content: str
    expected_absent: Literal[True] = True


class ReplaceFile(BaseModel):
    op: Literal["replace"] = "replace"
    path: str
    content: str
    expected_sha256: str


class DeleteFile(BaseModel):
    op: Literal["delete"] = "delete"
    path: str
    expected_sha256: str


FileEdit = Annotated[AddFile | ReplaceFile | DeleteFile, Field(discriminator="op")]


class CodeRevision(BaseModel):
    kind: Literal["code"]
    explanation: str
    impact: str
    plan: CodePlan                     # complete candidate plan; unchanged when source-only
    edits: list[FileEdit]


class DesignRevisionRequired(BaseModel):
    kind: Literal["design"]
    explanation: str
    blocking_ref: str                 # REQ/NFR/CON, UC, class, component or D reference


Revision = Annotated[CodeRevision | DesignRevisionRequired, Field(discriminator="kind")]


class RevisionDecision(BaseModel):
    decision: Revision


class CodeProposalPayload(BaseModel):
    plan: CodePlan
    edits: list[FileEdit]
    design_sha256: str
    impact: str
    findings: list[CodeFinding]


class CodeAgent(PhaseAgent):
    phase = Phase.CODE
    async def draft(self, ctx: PhaseContext) -> PhaseOutcome: ...
    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome: ...
    async def discuss(self, ctx: PhaseContext, message: str) -> str: ...
    def preview(self, workspace: Workspace, proposal: Proposal,
                option: int) -> list[tuple[str, str, str]]: ...
    async def accept(self, ctx: PhaseContext, proposal: Proposal,
                     option: int) -> PhaseOutcome: ...


def render_pyproject(plan: CodePlan) -> str: ...
def render_readme(plan: CodePlan, findings: list[CodeFinding]) -> str: ...
def load_plan(workspace: Workspace) -> CodePlan: ...             # P4 revision consumer
def load_runtime(workspace: Workspace) -> ProjectSpec: ...       # P6 consumer
def check_plan(plan: CodePlan, design: DesignModel,
               requirements: RequirementsDoc) -> list[CodeFinding]: ...
def check_code(plan: CodePlan, design: DesignModel, requirements: RequirementsDoc,
               files: Mapping[str, str], model: CodeModel) -> list[CodeFinding]: ...
def apply_edits(files: Mapping[str, str], edits: list[FileEdit]) -> AppliedCode: ...
```

`CodePlan`, `RuntimeSpec`, file ordering, finding rules and error semantics are public
contracts. New optional fields may be added; existing fields are not removed or retyped without
an explicit cross-module migration.

## `pyproject.toml` Contract

The file is rendered in a stable order. Minimum shape:

```toml
[project]
name = "todo"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = []

[project.scripts]
todo = "todo.cli:main"

[tool.aise]
entrypoint = ["python", "-m", "todo.cli"]
required_env = []

[tool.aise.codegen]
plan = "{\"package\":\"todo\",...}"
```

`port` is present in `[tool.aise]` only for a network service. `[project.scripts]` is present
only when both `script_name` and `script_callable` are set. P6 calls `load_runtime()` rather
than parsing undocumented fields itself. P4 stores the complete validated `CodePlan` as a JSON
string in `[tool.aise.codegen].plan` in the same atomic commit as the initial draft. Task 11
reloads it through `load_plan()` before every revision check and acceptance check; it never
replans or reconstructs the approved plan from source code. Older generated projects without
the optional `codegen` table remain valid inputs to `load_runtime()`, while `load_plan()` fails
with a focused contract error when the table is missing or malformed.

Revision model output may change the validated `CodePlan` and source/resource files, but it may
not author `pyproject.toml` or `README.md` directly. P4 deterministically rerenders both metadata
files from the candidate plan and final warning set, then stores their hash-guarded replacements
alongside source edits in the proposal. This preserves the no-model-written-TOML boundary while
still allowing dependency, runtime and documentation changes to appear in preview.

Validation at this boundary:

- package, project and script names are normalised once and validated;
- entrypoint arguments and environment-variable names are non-empty single-line strings;
- dependencies are registry-based PEP 508 requirements; options, local paths, URLs and VCS
  references are rejected;
- dependency names are unique after normalisation;
- no secret values appear anywhere in the plan or rendered files.

## Deterministic Checks

### Plan checks

`check_plan` reports errors for:

1. unsafe, duplicate or cross-package paths;
2. files outside `src/<package>/`;
3. missing, duplicate or unknown components/classes/requirements/use cases;
4. every non-`external` design class not assigned to exactly one Python file;
5. a planned class assigned to a component different from the approved design;
6. component dependency cycles or a generation order that violates `depends_on`;
7. an entrypoint that is not provided by a planned module/resource;
8. an unjustified, unsafe or duplicate third-party dependency;
9. an external component incorrectly planned as local source code;
10. missing files necessary for package import (`__init__.py`) or runtime entry.

### Source and alignment checks

`check_code` operates on the in-memory files and the adapter's `CodeModel`. An error prevents
the initial commit or proposal.

#### Syntax and completeness

- no `ParseIssue`;
- no empty concrete class/function bodies, `pass`, ellipsis, `TODO`, `FIXME` or
  `NotImplementedError` outside an approved abstract/interface definition;
- every public function and method has parameter and return annotations;
- no wildcard imports;
- no duplicate class definition by simple design name;
- every planned Python file exists and no unplanned generated source file is introduced.

#### Class and operation alignment

- every non-`external` design class exists exactly once;
- every design attribute and operation exists on its class with compatible visibility, name,
  parameters and return type;
- `enum` maps to an enum type; `interface` maps to an abstract/protocol-style contract;
  concrete stereotypes may not remain abstract;
- Python visibility mapping is deterministic: public/package `name`, protected `_name`,
  private `__name`; checks compare the normalised design name;
- type comparison normalises module qualification, whitespace, `Optional[T]` vs `T | None`
  and common collection aliases without treating incompatible types as equal.

#### Relations and behaviour

- inheritance and realization appear as code inheritance/abstract implementation;
- design associations appear as typed attributes with compatible multiplicity;
- design dependencies appear through parameters, return types, construction or imports;
- every class-to-class `call`/`async` sequence step resolves to a corresponding source method
  calling the target operation; unresolved dynamic dispatch is a warning only when the source
  expression and reviewer evidence still identify the intended operation;
- an `async` sequence call targets an async operation;
- return/note steps and actor/external-system participants are not incorrectly required as
  local code calls.

#### Component boundaries

- every generated class belongs to the module/component declared by the plan;
- internal imports across components follow the approved `depends_on` direction;
- code in a provider component never imports a consumer component;
- external components are reached through a local boundary/adapter whose external inputs and
  responses are validated.

#### Traceability

- each generated design class has a `# @trace -> class:<Name>` tag immediately associated with
  its definition;
- methods implementing sequence interactions carry the corresponding `UC-n` and functional
  requirement IDs;
- every functional requirement realised by the approved design reaches at least one code
  definition through `TraceIndex.realisations()`;
- code tags contain only known requirement/use-case/design addresses and produce no dangling
  trace references;
- generated resources without definitions use a valid file-level trace tag.

#### Quality and safety

- entrypoints are thin and delegate domain behaviour to the designed classes;
- `eval`, `exec`, dynamic source loading and `shell=True` are errors;
- secrets are read by name from the environment and never embedded as values;
- user input, environment configuration and third-party responses are validated at their
  boundaries;
- broad exception swallowing and silent fallback are reviewer findings;
- warnings include design ambiguities, best-effort unresolved calls and justified deviations;
  every deviation names the relevant design element.

### Reviewer scope

The reviewer does not repeat deterministic checks. It evaluates:

- whether acceptance criteria are implemented rather than only represented structurally;
- whether responsibilities follow the design and business logic is not placed in entrypoints;
- whether persistence, external APIs and concurrent/async behaviour handle expected failure
  paths from the requirements and decisions;
- whether code is readable and proportionate without speculative abstractions;
- whether any generated implementation is a placeholder disguised as valid syntax.

## Code Style

Generated Python follows the project's quality bar:

- Python 3.12, four spaces, line length 100, double-quoted strings;
- complete type annotations on public APIs and meaningful domain names from the design;
- `dataclass(slots=True)` for simple entity/value data where compatible with design decisions;
- imports grouped as standard library, third party, local; package-relative imports internally;
- small boundary functions, explicit errors and no one-letter names;
- comments explain non-obvious decisions; they do not restate code;
- trace comments are required metadata and sit directly above the definition they describe.

Example:

```python
from dataclasses import dataclass


# @trace -> class:Task, REQ-1
@dataclass(slots=True)
class Task:
    title: str

    # @trace -> UC-1, REQ-1
    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("title must not be empty")
```

## Changes to Other Modules

### `artifact-store`

- Reclassify `pyproject.toml` from `ArtifactKind.DEPLOYMENT` to `ArtifactKind.CODE`.
  Dependency/runtime changes then correctly mark tests and deployment stale.
- Keep the path allowlist unchanged; the file is already accepted.
- Update path and stale-propagation tests and the provider spec.

### `web-shell`

- Replace the code stand-in with `CodeAgent`; stand-ins remain for tests and deployment.
- Generalise proposal previews so the Code tab can show text before/after for every proposed
  source, resource, `pyproject.toml` or `README.md` change.
- Keep code editing, trace links, history and escaping rules unchanged.
- Add browser-checklist items for code proposal accept/discard and design-to-code navigation.

### `workflow`

- No protocol change is required: P4 uses the existing `PhaseAgent` and
  `AcceptsProposals` contracts.
- Code revisions use the existing proposal gate; the orchestrator still cannot accept,
  discard or approve.

### `python-adapter`

- `code_model()` remains the deterministic analysis boundary.
- `ProjectSpec` gains the backward-compatible field `required_env: list[str] = []`, required
  to preserve the approved runtime contract through `load_runtime()`.
- P6 consumes `RuntimeSpec` through `codegen.load_runtime()` and receives a `ProjectSpec`
  rather than duplicating TOML parsing.

### `design`

- No `DesignModel` change is required. P4 consumes the existing public model, renderer and
  checks.

## Acceptance Criteria

1. Starting P4 after approving design produces `src/<package>/**`, deterministic
   `pyproject.toml` and `README.md` in exactly one artefact commit and leaves code `in_review`.
   The initial workspace description is absent from every code-agent prompt.
2. Starting P4 with design errors, a component cycle, missing essential runtime information or
   pre-existing non-placeholder source files fails clearly and commits no artefact.
3. A valid `CodePlan` round-trips through Pydantic; every malformed path, unknown reference,
   uncovered class, unsafe dependency and invalid entrypoint has a focused failing test.
4. `render_pyproject(plan)` and `render_readme(plan, findings)` are deterministic. Parsing the
   rendered runtime through `load_runtime()` reproduces entrypoint, port, dependencies,
   Python version and required environment names; `load_plan()` reproduces the exact validated
   `CodePlan` needed by revisions after a process restart.
5. For the clean todo design, the generated `CodeModel` contains every design class,
   attribute, operation and relation exactly once with compatible types and visibility.
6. Every class-to-class call in the todo sequences is visible as a resolved call in the
   `CodeModel`; a crafted missing/wrong call produces an error finding naming the sequence and
   operation.
7. Component checks reject an undeclared cross-component import and accept imports following
   `depends_on`.
8. Trace navigation reaches code from every functional requirement, use case and design class
   in the clean fixture; malformed, unknown or missing tags are reported.
9. Placeholder concrete implementations, missing public annotations, wildcard imports,
   dynamic execution, embedded secrets and syntax errors block the commit.
10. Deterministic/reviewer errors trigger exactly one targeted repair for affected units.
    Remaining errors fail without a commit; remaining warnings appear in the summary and
    generated README.
11. `revise` creates a proposal and commits nothing. Its panel shows explanation, impact,
    warnings and before/after for every file.
12. Accepting a valid proposal rechecks and commits all edits once. Discard changes nothing.
    A changed source file or design fingerprint makes accept fail with a readable conflict and
    preserves current files.
13. A code request that contradicts the approved design creates no proposal and points the
    developer to the earliest requirement/design element that must change.
14. `discuss` answers from current requirements, decisions, code model and trace links without
    changing HEAD.
15. Through the web app: approve requirements → approve design → start code → inspect source
    and traces → request a code-level change → preview → accept/discard → approve code.
16. Security: all model-provided paths and edits pass the workspace allowlist; malicious code,
    paths, dependency strings and HTML in explanations cannot escape or execute in the aise UI.
17. The default suite covers `src/aise/phases/codegen/` at least 90%; project-wide pytest,
    Ruff and strict mypy are green.
18. Live eval on `todo-cli`, `library-web` and `group-chat` produces a draft with no error
    findings, no placeholders and complete class/use-case/requirement traces, or records an
    honest failure before asserting. The report includes files, dependencies, alignment
    coverage, findings, calls, tokens and duration.

## Project Structure

```text
src/aise/phases/codegen/
├── __init__.py       # public CodeAgent/models/check functions/runtime loader
├── models.py         # CodePlan, RuntimeSpec, findings, generated files and edits
├── planning.py       # plan validation, component ordering and public contracts
├── render.py         # deterministic pyproject.toml and README.md
├── checks.py         # design ↔ CodeModel, trace, quality and safety checks
├── edits.py          # hash-safe add/replace/delete and preview
└── agent.py          # planner/writer/reviewer/editor/discuss orchestration
src/aise/prompts/codegen/
├── plan.md
├── write.md
├── review.md
├── edit.md
└── discuss.md
tests/phases/codegen/
├── conftest.py
├── test_models.py
├── test_planning.py
├── test_render.py
├── test_checks.py
├── test_edits.py
├── test_agent_draft.py
├── test_agent_revise.py
├── test_integration.py
└── test_eval.py
tests/web/test_codegen_story.py
```

## Testing Strategy

### Pure tests

- Pydantic validation for every public model and edit variant.
- Golden tests for deterministic TOML/README rendering and stable ordering.
- One crafted failing case and one passing case per plan/alignment/quality/security rule.
- Hash-safe edit application: atomicity, add/replace/delete, conflicts and no-op handling.
- Type and visibility normalisation, relation matching and sequence-call matching.

### Agent tests

- `ScriptedLLM` controls every planner/writer/reviewer/editor answer.
- Exact call budgets: one initial plan, one writer per unit, one reviewer per unit and at most
  one repair per affected unit.
- Invalid structured output uses agent-core's existing repair mechanism; semantic findings use
  the single module-level repair pass.
- Assertions cover prompts: requirements/design are present; initial description and unrelated
  source internals are absent.

### Integration and web tests

- Real `Workspace`, git, workflow, `PythonAdapter` and trace index in `tmp_path`.
- Approved requirements/design → P4 draft → review → approval.
- Design change marks approved code stale; P4 revision realigns it.
- Code proposal previews, accept/discard, escaped model text and visible errors over HTTP.
- No Docker and no network in the default suite.

### Live evaluation

- Reuse the stored approved showcase designs; do not spend P2 calls during P4 evaluation.
- Record the report before assertions so partial failures remain evidence.
- `AISE_EVAL_CASES` filters cases for quota recovery.
- Generated code is not executed in P4 live eval; P5 owns behavioural execution.

## Boundaries

### Always

- Read generation intent from approved requirements and design only.
- Validate every structured model, path, dependency, runtime field and edit at its boundary.
- Keep deterministic checks separate from LLM review.
- Generate provider components before consumers and expose only public contracts across units.
- Rebuild `CodeModel` and rerun all checks after every repair and immediately before save.
- Add and validate trace tags for classes, use cases and requirements.
- Commit a valid initial draft or accepted revision atomically.
- Show every warning and remaining limitation to the developer.

### Ask first

- Changing `DesignModel`, `CodeModel`, `RuntimeSpec`, `CodePlan` or proposal payload contracts.
- Changing workspace layout, path classification or trace syntax.
- Allowing new dependency sources or adding an aise runtime dependency.
- Raising the repair/call budget or changing the model roles/default model chain.
- Generating another target language.

### Never

- Generate code directly from the initial project description.
- Let an LLM write files, TOML, git commits or paths without deterministic validation.
- Execute or import generated code on the host.
- Generate tests or deployment artefacts in P4.
- Save code with error findings, syntax errors, placeholders or dangling trace references.
- Overwrite developer changes or accept an edit whose expected hash no longer matches.
- Hard-code secrets or send secret values to a model.
- Auto-approve code or let the orchestrator accept/discard a proposal.
- Silence findings, weaken checks or delete failing tests to make generation appear successful.

## Success Criteria

- Every acceptance criterion is covered by a passing automated test except the explicitly live
  and browser-only parts.
- `todo-cli`, `library-web` and `group-chat` each produce structurally aligned, traceable source
  code without placeholder implementations or error findings.
- In the live demo, a developer can select a requirement, navigate through its use case and
  class into generated code, request a code-level change, inspect the proposal and decide
  whether to accept it.
- P5 can consume the generated project without special-case knowledge, and P6 can obtain its
  runtime solely through `load_runtime()`.
- Project-wide pytest, Ruff, formatting and strict mypy pass.

## Open Questions

None after approval. Approval includes two discovered consistency corrections: `pyproject.toml`
belongs to `ArtifactKind.CODE` rather than `DEPLOYMENT`, and the validated `CodePlan` is stored
under `[tool.aise.codegen]` so Task 11 can deterministically recheck revisions after restart.
