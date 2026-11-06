# Archived Tasks: codegen (P4)

Plan: [plan.md](plan.md) · Approved spec: [SPEC-codegen.md](../../../SPEC-codegen.md)

Every task also clears the project-wide bar: focused tests pass, project tests remain green,
`ruff check`, `ruff format --check` and strict `mypy` pass for changed code, no suppressions or
skipped tests are introduced, and unrelated changes (especially `showcases/`) are untouched.
Default agent tests use `ScriptedLLM`; real-model runs are marked `live` and require approval.

---

## Task 1: Correct artefact ownership and stale propagation

**Description:** Reclassify `pyproject.toml` from `DEPLOYMENT` to `CODE`. Prove that a metadata
change is handled as a code change: approved tests/deployment become stale, a hand edit can mark
approved design as drift-suspected under the existing rule, and deployment is not treated as the
originating phase. Update the provider specification.

**Acceptance criteria:**

- [x] `classify("pyproject.toml")` returns `ArtifactKind.CODE`; the allowlist is otherwise unchanged
- [x] Store tests reject the same unsafe and unsupported paths as before
- [x] Workflow stale tests prove downstream propagation from `Phase.CODE`
- [x] `SPEC-artifact-store.md` records ownership and rationale

**Verification:**
`uv run pytest tests/store/test_paths.py tests/workflow/test_stale.py -q`

**Dependencies:** None

**Files:** `src/aise/store/paths.py`, `tests/store/test_paths.py`,
`tests/workflow/test_stale.py`, `SPEC-artifact-store.md` · **Scope:** S

---

## Task 2: Public codegen models and boundary validation

**Description:** Create the public Pydantic contracts from the spec: plan/runtime/dependency,
planned files and generation units, contracts/generated files/findings, and discriminated
add/replace/delete edits. Validate names, single-line runtime values, environment names, PEP 508
registry dependencies, hashes and basic relative POSIX shape at model boundaries. Export only the
public contracts through `aise.phases.codegen`.

**Acceptance criteria:**

- [x] A valid `CodePlan` round-trips without data loss and preserves stable field ordering
- [x] Invalid package/project/script/env/runtime/dependency/hash values fail with focused messages
- [x] `FileEdit` discriminates all three operations and rejects ambiguous payloads
- [x] Mutable defaults do not leak between model instances
- [x] Downstream modules can import public contracts only from `aise.phases.codegen`

**Verification:** `uv run pytest tests/phases/codegen/test_models.py -q`

**Dependencies:** None

**Files:** `src/aise/phases/codegen/{__init__,models}.py`, `tests/phases/codegen/{__init__,test_models}.py`,
`pyproject.toml`, `uv.lock` · **Scope:** M

---

## Task 3: Plan validation, ordering and component contracts

**Description:** Implement pure `check_plan`, topological component ordering and derivation of
public `CodeContract`s. Validate workspace paths, package containment, duplicate/unknown
references, exact class coverage, component ownership, external components, import/runtime files,
dependency justification/source and generation order. Report cycles with the complete cycle.

**Acceptance criteria:**

- [x] Every non-external design class is assigned to exactly one planned Python file and its approved component
- [x] Unsafe/duplicate/cross-package paths and missing package/runtime files are errors
- [x] Unknown requirement/use-case/design refs and locally planned external components are errors
- [x] Component cycles and dependency-order violations name the involved components
- [x] Registry PEP 508 dependencies pass; URL, VCS, path, option and duplicate dependencies fail
- [x] Contracts expose only modules/classes/public functions required by dependent units

**Verification:** `uv run pytest tests/phases/codegen/test_planning.py -q`

**Dependencies:** Task 2

**Files:** `src/aise/phases/codegen/planning.py`,
`tests/phases/codegen/conftest.py`, `tests/phases/codegen/test_planning.py` · **Scope:** M

---

## Checkpoint A: contracts and plan

- [x] AC 3 is covered by focused positive and negative tests
- [x] Task 1 ownership/stale regression is green
- [x] `uv run ruff check src/aise/phases/codegen tests/phases/codegen`
- [x] `uv run ruff format --check src/aise/phases/codegen tests/phases/codegen`
- [x] `uv run mypy src`
- [x] Human review of public fields, error semantics and module boundary

---

## Task 4: Deterministic metadata rendering and runtime loading

**Description:** Render stable `pyproject.toml` and generated-project `README.md` from a validated
plan and findings. Parse `[project]` and `[tool.aise]` back through `load_runtime()` without
executing project code. Add backward-compatible `required_env: list[str] = []` to `ProjectSpec`
so approved runtime metadata remains lossless.

**Acceptance criteria:**

- [x] Rendering the same input twice is byte-identical with stable dependency/env ordering
- [x] Optional script and port sections appear only when configured
- [x] README lists entrypoint, env names, component/module mapping, dependencies and warnings
- [x] `load_runtime()` reproduces entrypoint, port, dependencies, Python version and required env names
- [x] Malformed TOML, undocumented/missing runtime fields and unsafe values fail readably
- [x] Existing `ProjectSpec` construction remains compatible because the new field defaults empty

**Verification:**
`uv run pytest tests/phases/codegen/test_render.py tests/adapters/test_project_spec.py -q`

**Dependencies:** Task 2

**Files:** `src/aise/adapters/base.py`, `src/aise/phases/codegen/render.py`,
`tests/adapters/test_project_spec.py`, `tests/phases/codegen/test_render.py`,
`SPEC-python-adapter.md` · **Scope:** M

---

## Task 5: Source inventory, syntax, completeness and safety checks

**Description:** Establish `check_code` over in-memory files and `CodeModel`. Cover parse issues,
planned/generated inventory, duplicate definitions, concrete placeholders, public annotations,
wildcard imports, dynamic execution, embedded secrets and unsafe boundary patterns. Keep findings
stable, deduplicated and sortable by path/rule/element.

**Acceptance criteria:**

- [x] Parse issues, missing planned files and unplanned generated source files are errors
- [x] `pass`, ellipsis, TODO/FIXME and `NotImplementedError` block concrete implementations but allow approved abstract/interface bodies
- [x] Public methods/functions require parameter and return annotations
- [x] Wildcard imports, duplicate design-class definitions, `eval`, `exec`, dynamic source loading and `shell=True` are errors
- [x] Secret-looking literal values are errors while reading named environment variables is accepted
- [x] The clean shared fixture produces none of these findings

**Verification:** `uv run pytest tests/phases/codegen/test_checks.py -q -k 'inventory or quality or safety'`

**Dependencies:** Tasks 2 and 3

**Files:** `src/aise/phases/codegen/checks.py`,
`tests/phases/codegen/test_checks.py` · **Scope:** M

---

## Task 6: Class, operation, relation and component alignment

**Description:** Extend `check_code` with type/visibility normalisation and exact structural
alignment. Match classes, attributes, operations, stereotypes, inheritance/realisation,
associations/dependencies and approved component ownership/import direction.

**Acceptance criteria:**

- [x] Every non-external design class, attribute and operation exists exactly once with compatible visibility and type
- [x] Type comparison normalises qualification, whitespace, common collections and optional unions without equating incompatible types
- [x] Enum/interface/abstract/concrete stereotypes map to compatible Python structures
- [x] Inheritance, realisation, association multiplicity and design dependencies are represented
- [x] Generated classes live in their planned component; internal imports follow `depends_on`
- [x] Provider-to-consumer imports and undeclared cross-component imports are errors
- [x] External components are reached through a local validated boundary rather than generated as local internals

**Verification:** `uv run pytest tests/phases/codegen/test_checks.py -q -k 'alignment or relation or component'`

**Dependencies:** Task 5

**Files:** `src/aise/phases/codegen/checks.py`,
`tests/phases/codegen/test_checks.py` · **Scope:** M

---

## Checkpoint B: metadata and static structure

- [x] AC 4, 5 and 7 plus structural parts of AC 9 are covered
- [x] ProjectSpec compatibility and spec change reviewed
- [x] `uv run pytest tests/adapters tests/phases/codegen -q`
- [x] Ruff checks/format and strict mypy are green
- [x] Human review of finding severity and type normalisation

---

## Task 7: Sequence-call and traceability checks

**Description:** Complete `check_code` with behaviour and trace proof. Match class-to-class call
and async sequence steps to resolved adapter calls, and verify code trace tags against known
requirements, use cases and design addresses through the real `TraceIndex` semantics.

**Acceptance criteria:**

- [x] Every class-to-class call/async step in the clean fixture resolves to the intended method
- [x] Missing/wrong calls name sequence, source, target and operation as an error
- [x] Async sequence calls require an async target; actor/external/note/return steps are excluded correctly
- [x] Every generated class has an adjacent class trace; interaction methods carry use-case and functional requirement IDs
- [x] Every functional requirement, use case and design class reaches at least one code definition
- [x] Unknown, malformed, dangling or missing tags are errors; resource file-level tags work
- [x] Best-effort dynamic dispatch is only a warning when source expression and evidence identify the intended target

**Verification:** `uv run pytest tests/phases/codegen/test_checks.py tests/store/test_trace_code.py -q -k 'call or trace'`

**Dependencies:** Task 6

**Files:** `src/aise/phases/codegen/checks.py`,
`tests/phases/codegen/test_checks.py`, `tests/store/test_trace_code.py` · **Scope:** M

---

## Task 8: Hash-safe file edits and proposal previews

**Description:** Implement pure, atomic full-file add/replace/delete application over a current
file mapping. Validate every path through the workspace allowlist, verify absence or SHA-256,
reject duplicate/conflicting operations, and produce deterministic before/after preview plus
changed-file impact without writing.

**Acceptance criteria:**

- [x] Add, replace and delete each have positive, no-op and conflict tests
- [x] One invalid edit makes the complete edit set fail without partial output
- [x] Expected hashes are checked against exact current bytes; conflicts name the path
- [x] Traversal, absolute, backslash, `.git`, tests/deploy/design and unsupported root paths are rejected
- [x] Preview order is deterministic and includes empty before/after for adds/deletes
- [x] Applying an edit list never mutates the caller's mapping

**Verification:** `uv run pytest tests/phases/codegen/test_edits.py -q`

**Dependencies:** Task 2

**Files:** `src/aise/phases/codegen/edits.py`,
`tests/phases/codegen/test_edits.py` · **Scope:** M

---

## Task 9: Planner and component-writer pipeline

**Description:** Implement the first half of `CodeAgent.draft`: load and validate approved
requirements/design, refuse dirty/pre-existing source, call the planner with one semantic retry,
then call one writer per internal component in dependency order. Writers receive only their
design slice, requirements/use cases and public dependency contracts. Render metadata and return
the complete in-memory draft without saving yet.

**Acceptance criteria:**

- [x] Design errors, cycles, missing runtime data and existing non-placeholder source fail before any save
- [x] Planner receives approved requirements/design/decisions but never the initial project description
- [x] One invalid plan gets exactly one corrective planner call; a second invalid plan fails
- [x] Writers run once per internal unit in dependency order; external components get no writer call
- [x] Consumer prompts include dependency public contracts and omit dependency internals/unrelated components
- [x] Generated paths/content are model-validated and metadata is rendered deterministically
- [x] The task writes no workspace artefact

**Verification:** `uv run pytest tests/phases/codegen/test_agent_draft.py -q -k 'plan or writer'`

**Dependencies:** Tasks 3, 4 and 7

**Files:** `src/aise/phases/codegen/agent.py`,
`src/aise/prompts/codegen/plan.md`, `src/aise/prompts/codegen/write.md`,
`tests/phases/codegen/test_agent_draft.py` · **Scope:** M

---

## Checkpoint C: behaviour, edits and in-memory generation

- [x] AC 6 and 8 plus pure conflict/security parts of AC 12 and 16 are covered
- [x] Agent prompt assertions prove approved-input and least-context boundaries
- [x] `uv run pytest tests/phases/codegen tests/store/test_trace_code.py -q`
- [x] Ruff checks/format and strict mypy are green
- [x] Human review of prompts, generation order and call budgets

---

## Task 10: Reviewer, one repair pass and atomic initial draft

**Description:** Complete initial generation: build `CodeModel`, run all deterministic checks,
ask one reviewer per component for semantic findings, deduplicate them, call the editor exactly
once for each unit with errors, rebuild/recheck globally, and either abort or save every artefact
in one commit. Warning-only results are recorded in the summary and README.

**Acceptance criteria:**

- [x] Reviewer receives component source, global plan and check summary, and returns findings only
- [x] Deterministic/reviewer errors cause exactly one editor call for each affected unit
- [x] Repaired output is fully reparsed and globally rechecked; no local-only shortcut exists
- [x] Remaining errors return a readable failure and leave HEAD/artifacts unchanged
- [x] Clean/warning-only output saves `src/**`, `pyproject.toml` and `README.md` in exactly one commit
- [x] Warnings appear in both phase summary and rendered README
- [x] Successful workflow draft ends with `Phase.CODE` in review, never approved

**Verification:** `uv run pytest tests/phases/codegen/test_agent_draft.py -q`

**Dependencies:** Task 9

**Files:** `src/aise/phases/codegen/agent.py`,
`src/aise/prompts/codegen/review.md`, `src/aise/prompts/codegen/edit.md`,
`tests/phases/codegen/test_agent_draft.py` · **Scope:** M

---

## Task 11: Revision proposals, safe accept and code discussion

**Description:** Implement `revise`, `preview`, `accept` and `discuss`. A revision request is
classified against the approved design; valid code-level changes become one hash-guarded proposal
with current design fingerprint, impact, warnings and text previews. Accept reloads current files
and design plus the persisted validated `CodePlan`, applies atomically, reruns every check and
commits once. Discussion is read-only; revisions never replan or infer the plan from source.

**Acceptance criteria:**

- [x] `revise` creates a proposal and changes neither artefacts nor HEAD
- [x] A design-contradicting request creates no proposal and names the earliest requirement/design element to change
- [x] Proposal payload contains validated edits, expected hashes, design fingerprint, impact and findings
- [x] Preview lists every added/replaced/deleted source/resource/TOML/README file
- [x] Accept refuses changed source, changed design, unsafe paths or new error findings and preserves current files
- [x] Valid accept commits all edits once; discard changes nothing through the existing workflow
- [x] `discuss` uses requirements, decisions, code model and traces and leaves HEAD unchanged

**Verification:** `uv run pytest tests/phases/codegen/test_agent_revise.py -q`

**Dependencies:** Tasks 8 and 10

**Files:** `src/aise/phases/codegen/agent.py`,
`src/aise/prompts/codegen/edit.md`, `src/aise/prompts/codegen/discuss.md`,
`tests/phases/codegen/test_agent_revise.py` · **Scope:** M

---

## Task 12: Workflow, trace and web integration

**Description:** Register `CodeAgent` as the real code phase and prove the complete developer
story with real workspace/git/workflow/adapter/trace/web layers. Generalise proposal presentation
only where needed so arbitrary text files use the existing preview protocol. Preserve escaping,
developer-only accept/discard/approve gates and stand-ins for P5/P6.

**Acceptance criteria:**

- [x] Approved requirements/design can start code; generated code enters review and can be approved only by the developer
- [x] A later design change marks approved code stale; a valid P4 proposal can realign it
- [x] Code tab shows generated files and trace navigation works requirement → use case/class → code
- [x] Web revision shows explanation, impact, warnings and every before/after file
- [x] Accept/discard routes enforce pending proposal and developer gates; orchestrator has no acceptance tool
- [x] Model HTML is escaped; malicious paths/content/dependency strings cannot escape or execute in the aise UI
- [x] Real-browser checklist covers draft inspection, trace navigation, proposal accept and discard

**Verification:**
`uv run pytest tests/phases/codegen/test_integration.py tests/web/test_codegen_story.py -q`
plus the P4 section of `docs/web-checklist.md`

**Dependencies:** Tasks 1, 10 and 11

**Files:** `src/aise/web/agents.py`, `src/aise/web/templates/partials/proposal.html`,
`tests/phases/codegen/test_integration.py`, `tests/web/test_codegen_story.py`,
`docs/web-checklist.md` · **Scope:** M

---

## Checkpoint D: complete local P4 story

- [x] AC 1, 2 and 10–16 pass with ScriptedLLM and real integration layers
- [x] Browser checklist completed with evidence/notes
- [x] `uv run pytest tests/phases/codegen tests/web/test_codegen_story.py -q`
- [x] `uv run pytest -q`
- [x] Ruff check/format over `src tests` and strict mypy over `src` are green; the broader `.`
      scan is intentionally not applied to the untracked, user-owned `showcases/todo-demo/`.
- [ ] Human review of the complete draft/revise/discuss/approve flow

---

## Task 13: Live evaluation, coverage and final evidence

**Description:** Reuse stored approved designs for `todo-cli`, `library-web` and `group-chat`.
Run the real planner/writer/reviewer/repair flow without executing generated code. Write each
case's report before asserting so failures remain evidence. Record files, dependencies, alignment
coverage, traces, findings, calls, tokens and duration; support per-case recovery through
`AISE_EVAL_CASES`.

**Acceptance criteria:**

- [x] All three cases use stored approved P2 inputs and spend no design-generation calls
- [x] Reports are written before assertions and retain partial/error results
- [x] Case filter selects one or several named cases and rejects unknown names clearly
- [x] Each success has no error finding, no placeholder and complete class/use-case/requirement traces
- [x] Any failure is reported honestly with stage, findings and call/token/duration evidence
- [x] Default coverage of `src/aise/phases/codegen/` is at least 90%
- [x] Project-wide pytest, Ruff checks/format and strict mypy pass
- [x] CAPABILITY-MAP is changed from planned to done only after all evidence is green/reviewed

**Evidence:** Successful static-only live reports for `todo-cli`, `library-web` and
`group-chat` are recorded in `docs/eval/`; each reports zero errors and complete class,
use-case and requirement trace coverage. P4 line coverage is 95%. Recovery attempts and
their failures remain recorded rather than being overwritten.

**Verification:**

- `uv run pytest -m live tests/phases/codegen/test_eval.py -q`
- `uv run pytest --cov=src/aise/phases/codegen --cov-report=term-missing -q`
- `uv run pytest -q`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy src`

**Dependencies:** Task 12

**Files:** `tests/phases/codegen/eval/__init__.py`,
`tests/phases/codegen/eval/cases.py`, `tests/phases/codegen/test_eval.py`,
`docs/eval/` · **Scope:** M

---

## Checkpoint E: module complete

- [x] All 18 acceptance criteria in `SPEC-codegen.md` are covered
- [x] P4 module coverage is at least 90%
- [x] Three showcase reports and browser evidence exist
- [x] Full project quality gates are green without suppressions, skipped tests or weakened checks
- [x] CAPABILITY-MAP and task status reflect evidence, not intent
- [ ] Human review complete

---

## Carried-over project checks (tracked, not silently closed by P4)

- [ ] P3 click-to-comment browser item and design-refinement human review
- [ ] Previously quota-blocked P1 eval cases
- [ ] Human review of archived P0–P3 modules
- [ ] General browser checklist and final UI polish
- [ ] Decision on untracked `showcases/todo-demo/`
- [ ] Optional provider-resilience experiment only if still needed
