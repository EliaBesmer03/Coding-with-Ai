# Spec: artifact-store

Module id: `artifact-store` · Depends on: — · Package: `src/aise/store/`
Inherits stack, commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Persist every artefact of one developed software project (requirements, UML diagrams,
code, tests, deployment files) as plain files in a git repository, and maintain the
**traceability** between them: which design elements, code and tests realise which
requirement. Every other phase reads and writes artefacts only through this module.

The module is the foundation for three grading criteria:
- **C2 (alignment under change):** one commit per change lists exactly which artefacts a
  change touched; hand edits outside aise show up as uncommitted changes.
- **C5 (requirement ↔ diagram ↔ code navigation):** the trace index answers "where is
  REQ-2 realised?" and "which requirement does this class serve?".
- **P3/P7 (self-review, drift):** the index reports uncovered requirements and dangling
  references.

**Consumers:** `workflow` and all phase modules (read/write artefacts, query traces);
`web-shell` (shows files, history, trace navigation); `python-adapter` (supplies
code/test trace extraction, see Interfaces).

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Traceability | **Inline `@trace` tags** in each artefact + a **derived index** rebuilt by scanning. Tags survive hand edits; drift is visible. |
| Requirements format | **Markdown** (`requirements.md`) with YAML front-matter for document metadata and one `## REQ-n · Title` section per requirement. |
| Versioning | **One git repository per developed project**, **one commit per change** (agent or developer), author and reason recorded. |
| Git access | `git` CLI via `subprocess` (argument lists, never a shell). No new dependency. |

## Workspace Layout

```
<workspace>/                  ← one git repo per developed project, e.g. a "todo" app
├── .aise/
│   ├── project.toml          → name, slug, description, created, language = "python"
│   ├── trace.json            → derived trace index (gitignored, rebuildable)
│   └── logs/                 → agent event logs (gitignored)
├── requirements.md           → P1
├── design/                   → P2/P3, Mermaid sources
│   ├── use-case.mmd
│   ├── class.mmd
│   ├── sequence-<name>.mmd
│   ├── activity-<name>.mmd
│   ├── component.mmd
│   └── deployment.mmd
├── src/<package>/            → P4
├── tests/                    → P5
├── deploy/                   → P6 (Dockerfile, docker-compose.yml, start.sh, config)
├── README.md
├── pyproject.toml            → code dependencies and runtime metadata (owned by P4, read by P6)
└── .gitignore                → created by the store (.aise/trace.json, .aise/logs/, caches)
```

`pyproject.toml` is classified as `ArtifactKind.CODE`: P4 owns dependencies and runtime
metadata, while P6 only consumes that contract. Consequently, changing it makes approved tests
and deployment stale just like changing `src/**`.

Workspaces live under a configurable root, `AISE_WORKSPACES` (default `./workspaces/`, which is
gitignored in the aise repo). Showcases reach the submission repo via `export` (see Decisions).

## Artefact Formats

### requirements.md

```markdown
---
project: todo
version: 3
---

## REQ-2 · Mark a task as done
- type: functional
- priority: must
- source: "completing is most important"

As a user I want to mark a task as done so that I see what is left.

**Acceptance**
- Done tasks are shown struck through
- A done task can be reopened

## Open questions
- Should deleted tasks be recoverable?
```

- IDs: `REQ-<n>` (functional), `NFR-<n>` (non-functional), `CON-<n>` (constraint). IDs are
  never reused after deletion.
- `type` ∈ functional | non-functional | constraint; `priority` ∈ must | should | could | wont.
- `## Open questions` is optional and holds the clarifying questions still to be answered (P1).
- `render(parse(text)) == text` for files the store wrote (stable round trip, so diffs stay clean).

### Diagrams (Mermaid)

`design/<kind>[-<name>].mmd`, kind ∈ use-case | class | sequence | activity | component |
deployment. The store treats the Mermaid body as opaque text; it only reads trace tags.
`design/design.json` (the structured design model of P2, see SPEC-design.md) is also kind
`DIAGRAM`, so it belongs to the design phase; it is not scanned for trace tags.
Use cases get IDs `UC-<n>`, declared in the use-case diagram.

### Trace tags

One syntax for all artefacts: `@trace <element> -> <ID>, <ID>` inside a comment.

| Artefact | Example | Element |
|---|---|---|
| Mermaid | `%% @trace TaskService -> REQ-2, UC-1` | named in the tag |
| Python code | `# @trace -> REQ-2` on the line above `class TaskService:` | the next definition (resolved by `python-adapter`) |
| Python test | `# @trace -> UC-1, REQ-2` above `def test_add_task():` | the next test function |

A use case is defined by a tag in `design/use-case.mmd` whose element is the UC id
(`%% @trace UC-1 -> REQ-1`). A design element is addressed as `<diagram>:<element>`, e.g. `class:TaskService`,
`sequence-add-task:TaskService.add`. Code tags may also reference design elements:
`# @trace -> class:TaskService`.

## Public Interface (contract for consumers)

```python
# aise.store
class ArtifactKind(StrEnum):
    REQUIREMENTS = "requirements"; DIAGRAM = "diagram"; CODE = "code"
    TEST = "test"; DEPLOYMENT = "deployment"; DOC = "doc"

class Author(BaseModel):
    kind: Literal["agent", "developer"]
    name: str                          # e.g. "design-agent", or the developer's git name

class FileChange(BaseModel):
    path: str                          # workspace-relative, POSIX
    content: str | None                # None = delete

class Commit(BaseModel):
    sha: str
    author: Author
    reason: str
    at: datetime
    files: list[str]

class Adoption(BaseModel):              # adopt_changes: files outside the allowlist are
    commit: Commit | None               # reported in `ignored`, never committed
    ignored: list[str]

class Workspace:
    @classmethod
    def create(cls, root: Path, name: str, description: str) -> "Workspace": ...
    @classmethod
    def open(cls, root: Path) -> "Workspace": ...

    def read(self, path: str) -> str: ...
    def files(self, kind: ArtifactKind | None = None) -> list[str]: ...
    def kind_of(self, path: str) -> ArtifactKind: ...
    def save(self, changes: list[FileChange], author: Author, reason: str) -> Commit: ...

    def requirements(self) -> RequirementsDoc: ...
    def save_requirements(self, doc: RequirementsDoc, author: Author, reason: str) -> Commit: ...

    def history(self, path: str | None = None, limit: int = 50) -> list[Commit]: ...
    def diff(self, sha: str) -> str: ...
    def read_at(self, sha: str, path: str) -> str | None: ...  # artefact at an older commit
    def uncommitted_changes(self) -> list[str]: ...         # hand edits since last commit
    def adopt_changes(self, author: Author, reason: str) -> Adoption: ...  # commit + ignored paths
    def save_system(self, changes: list[FileChange], author: Author, reason: str) -> Commit: ...
    # only .aise/workflow.json, .aise/conversations/<name>.jsonl and
    # .aise/proposals/<phase>.json (for workflow, never agents)

    def trace_index(self) -> TraceIndex: ...
    def export(self, target: Path) -> None: ...             # artefacts + history.bundle

class TraceIndex:
    def where(self, trace_id: str) -> list[TraceRef]: ...   # REQ-2 → diagrams, code, tests
    def ids_of(self, path: str, element: str | None = None) -> list[str]: ...
    def realisations(self, trace_id: str) -> list[TraceRef]: ...  # transitive: REQ ← UC/element ← code/test
    def uncovered(self) -> list[Coverage]: ...              # requirement lacking design/code/test
    def dangling(self) -> list[TraceRef]: ...               # tags pointing at unknown IDs

class TraceExtractor(Protocol):                             # implemented by python-adapter
    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]: ...
    # (element, line, ids) as plain tuples, so python-adapter never imports aise.store
```

`Workspace` takes `extractors: dict[ArtifactKind, TraceExtractor]` for code/test. Without
them it falls back to file-level tags (element = None). `python-adapter` conforms to the
`Protocol` without importing `aise.store`, so the map's dependency direction stays intact.

Errors: `StoreError` (base), `UnsafePathError`, `ArtifactFormatError` (with file and line),
`WorkspaceNotFoundError`, `GitError`.

## Security (trust boundaries)

Paths and content written by agents are **LLM output → untrusted**. Hand edits are
developer input and may be malformed.

- **Path allowlist.** `save` accepts only `requirements.md`, `README.md`, `pyproject.toml`,
  `design/*.mmd`, `design/design.json`,
  `src/**`, `tests/**`, `deploy/**`. Everything else is rejected with `UnsafePathError`,
  in particular `.git/**` (hooks = code execution), `.aise/**`, `.gitignore`, absolute paths,
  `..` and symlinks that resolve outside the workspace.
- **Deletes** only for files that are tracked by git and pass the allowlist (ownership
  evidence before the operation).
- **Size cap** of 1 MB per file and 200 files per `save` (runaway output).
- **Git hardening:** repo created by the store; every git call uses an argument list,
  `-c core.hooksPath=/dev/null`, explicit `user.name`/`user.email` per author; commit
  messages are passed via stdin, never interpolated into a command.
- **No secrets in workspaces:** `save` refuses content that contains the value of a
  `*_API_KEY`/`*_TOKEN`/`*_SECRET` environment variable.

## Acceptance Criteria

1. `Workspace.create` produces the layout above, a `.gitignore`, `project.toml` and an
   initial commit; `Workspace.open` on a non-workspace raises `WorkspaceNotFoundError`.
2. `save` with several files creates **exactly one** commit whose author, reason and file
   list come back from `history()`; `history(path)` filters by file.
3. Requirements round trip: `parse(render(doc)) == doc` and `render(parse(text)) == text`
   for store-written text; a malformed hand edit raises `ArtifactFormatError` naming the
   line; duplicate IDs are rejected.
4. `uncommitted_changes()` lists files edited outside aise; `adopt_changes` commits them
   with a developer author.
5. Path safety: every disallowed path in the Security section is rejected and the
   workspace (including `.git/`) is unchanged.
6. Trace index from Mermaid tags and requirements: `where("REQ-2")` returns the tagged
   diagram elements; tags on unknown IDs appear in `dangling()`.
7. With an injected code/test extractor (a fake in tests), `where("REQ-2")` also returns
   code and test refs, and `uncovered()` lists requirements missing design, code or tests.
8. The trace index is rebuilt automatically when HEAD or the working tree changed and is
   otherwise served from `.aise/trace.json`.
9. `kind_of` maps every allowed path to its `ArtifactKind`.
10. `export(target)` copies all tracked files (without `.git/`, `.aise/logs/`) to `target`
    and writes `target/history.bundle`; cloning the bundle reproduces the full history.

## Testing Strategy (module-specific)

- `tests/store/test_workspace.py`: create/open, save/history/diff, uncommitted/adopt
  (real git in `tmp_path`).
- `tests/store/test_paths.py`: the path allowlist, including symlink escape and `.git/hooks`.
- `tests/store/test_requirements.py`: parse/render round trip, malformed input with line numbers.
- `tests/store/test_trace.py`: Mermaid tag extraction, fake code extractor, `uncovered`,
  `dangling`, cache invalidation.
- Coverage of `src/aise/store/` ≥ 90 %. No LLM involved; no `live` tests needed.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** go through the path allowlist for every write; one commit per `save`.
- **Ask first:** changing the workspace layout, the requirements format or the tag syntax
  (all phase agents' prompts depend on them).
- **Never:** import from `aise.core` or any phase module; run git through a shell; write
  outside the workspace.

## Success Criteria

- All acceptance criteria covered by passing tests; `ruff`, `mypy --strict` clean.
- A short script creates a todo workspace, saves requirements plus a tagged class diagram
  in two commits, and prints `where("REQ-1")` and the history.

## Decisions on former open questions (2026-10-15)

1. **Showcases in the submission repo:** workspaces live under the gitignored `workspaces/`.
   A later `export` step (in `workflow`/CLI, not in this module) copies the artefacts into
   `showcases/<slug>/` and adds `history.bundle` (`git bundle --all`) so the full change
   history is submitted. This module provides `Workspace.export(target)` for it.
2. **Developer git identity:** `user.name`/`user.email` from the global git config, falling
   back to `developer` / `developer@aise.local`.

## Open Questions

None.
