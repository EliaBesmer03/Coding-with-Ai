# Spec: design (P2)

Module id: `design` · Depends on: `requirements` (and through `workflow`: agent-core,
artifact-store, python-adapter) · Package: `src/aise/phases/design/` · Inherits stack,
commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Turn the approved requirements into a UML design the developer can see, question and change:
use cases, classes, sequences and the architecture (components, deployment), each rendered as
a Mermaid diagram in the web app. Replaces the stand-in for the design phase.

The design is held in **one structured model**, `design/design.json`; the diagrams are
generated from it. That is what makes the later phases work:
- **P3 / C2:** a change edits one model, every diagram is re-rendered, so diagrams cannot
  contradict each other.
- **P4 / C5:** code generation reads typed classes, operations and sequences, so the code can
  visibly follow the design.
- **P7 / C2:** drift detection compares the python-adapter's `CodeModel` with the
  `DesignModel`, both structured, deterministically.
- **P2 "discuss":** a decision log records why the design looks the way it does.

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Source of truth | **Structured model** `design/design.json`; `design/*.mmd` are generated views (with `@trace` tags). Requires `artifact-store` to allow `design/design.json` (kind `DIAGRAM`, phase design). |
| Generation | **Pipeline per view**: use cases → domain (classes, relations) → behaviour (one sequence per use case) → architecture (components, deployment). Then deterministic consistency checks + a critic agent; views with findings are regenerated once with the findings. |
| Rationale | **Decision log in the model**: each stage records the significant decisions (context, decision, alternatives, consequences, affected elements, related requirements); "why?" is answered from it. |
| Hand-edited diagrams | Out of scope for P2: a `.mmd` that differs from its rendering is reported as a `hand-edited-view` finding; importing hand edits into the model belongs to P3/P7. |
| Activity diagrams | Not generated in P2 (sequences cover behaviour); may be added in P3 for complex flows. |

## Design model (`design/design.json`, Pydantic)

```python
class Actor(BaseModel):          name: str; description: str = ""
class UseCase(BaseModel):        id: str                      # "UC-1", assigned by code
                                 name: str; actors: list[str]; requirements: list[str]
                                 description: str = ""
class Attribute(BaseModel):      name: str; type: str; visibility: Visibility = "public"
class Parameter(BaseModel):      name: str; type: str
class Operation(BaseModel):      name: str; parameters: list[Parameter] = []
                                 returns: str | None = None; visibility: Visibility = "public"
class DesignClass(BaseModel):    name: str                    # PascalCase identifier
                                 stereotype: Literal["entity","value","service","repository",
                                     "controller","interface","enum","external"]
                                 description: str = ""; attributes: list[Attribute] = []
                                 operations: list[Operation] = []; requirements: list[str] = []
class Relation(BaseModel):       kind: Literal["inheritance","realization","association",
                                     "aggregation","composition","dependency"]
                                 source: str; target: str; label: str = ""
                                 source_multiplicity: str = ""; target_multiplicity: str = ""
class Step(BaseModel):           source: str; target: str; message: str   # "complete(task_id)"
                                 kind: Literal["call","return","async","note"] = "call"
                                 condition: str = ""
class Sequence(BaseModel):       name: str                    # slug, e.g. "complete-task"
                                 use_case: str; participants: list[str]; steps: list[Step]
class Component(BaseModel):      name: str; kind: Literal["ui","service","database",
                                     "external","library","cli"]
                                 description: str = ""; classes: list[str] = []
                                 depends_on: list[str] = []; technology: str = ""
class Node(BaseModel):           name: str; kind: Literal["container","host","browser",
                                     "external","device"]
                                 hosts: list[str] = []; technology: str = ""
                                 connects_to: list[Link] = []   # Link{node, protocol}
class Decision(BaseModel):       id: str                      # "D-1", assigned by code
                                 title: str; context: str; decision: str
                                 alternatives: list[str] = []; consequences: str = ""
                                 elements: list[str] = []     # "class:TaskService", "UC-2", …
                                 requirements: list[str] = []
class DesignModel(BaseModel):    version: int = 0; actors; use_cases; classes; relations;
                                 sequences; components; nodes; decisions
```

IDs (`UC-n`, `D-n`) are assigned by code with the same rules as requirement IDs (stable, never
reused, highest ever used from history). Class and operation names must be identifiers.

## Generated views (`render.py`)

| File | Mermaid | Trace tags |
|---|---|---|
| `design/use-case.mmd` | `flowchart LR`: actors as `((name))`, use cases as `(["UC-1: name"])`, actor–use-case links | `%% @trace UC-n -> REQ-…` (defines the use cases for the trace index) |
| `design/class.mmd` | `classDiagram` with stereotypes, attributes, operations, relations, multiplicities | `%% @trace <Class> -> REQ-…` |
| `design/sequence-<name>.mmd` | `sequenceDiagram` with participants (actors, classes, components) and steps | `%% @trace <name> -> UC-n` |
| `design/component.mmd` | `flowchart` with one node per component, dependencies, classes listed | `%% @trace <Component> -> class:…` |
| `design/deployment.mmd` | `flowchart` with nodes as subgraphs hosting components, labelled connections | `%% @trace <Node> -> <component ids>` |

Rendering is deterministic (same model → same text, sorted where order is not meaningful).
All names and labels from the model are sanitised: identifiers reduced to `[A-Za-z0-9_]`,
labels quoted with `"` escaped, no Mermaid directives (`%%{`, `click`, `style`, `classDef`,
`linkStyle`) can be injected through model text.

## Consistency checks (`checks.py`, pure)

| Rule | Finding |
|---|---|
| `uncovered-requirement` | a functional requirement no use case lists (error) |
| `unknown-reference` | a use case, sequence, relation, component, node or decision refers to something that does not exist (error) |
| `unknown-operation` | a sequence `call` step to a class names an operation the class does not have (error) |
| `class-without-requirement` | an entity/service class that no requirement or use case explains (warning) |
| `duplicate-name` | two classes, components or nodes with the same name (error) |
| `invalid-identifier` | a class/operation/attribute name that is not a valid identifier (error) |
| `use-case-without-sequence` | a use case with no sequence diagram (warning) |
| `unassigned-class` | components exist but a class belongs to none (warning) |
| `hand-edited-view` | a `design/*.mmd` file differs from its rendering (warning) |
| `duplicate-decision` | a decision repeats an earlier one: same title, or same elements and a near-identical decision text (warning; added with P3) |
| `orphan-element` | an actor in no use case, or a component no node hosts while nodes exist (warning; added with P3) |

## Agents and flow

| Agent (prompt) | Produces |
|---|---|
| use cases (`design/usecases`) | actors, use cases (with requirement IDs), decisions |
| domain (`design/domain`) | classes (attributes, operations), relations, decisions |
| behaviour (`design/behaviour`) | one sequence per use case, using only known classes/operations (may add operations it needs, reported back to the domain) |
| architecture (`design/architecture`) | components (class assignment, dependencies, technology), deployment nodes, decisions |
| critic (`design/critic`) | findings: missing behaviour, unclear responsibilities, wrong relations, over-engineering |
| discuss (`design/discuss`) | answers "why?" from the decision log, model and requirements |

```
draft(ctx):  requirements (approved) ─► use cases ─► domain ─► behaviour ─► architecture
             ─► merge + assign IDs ─► checks + critic ─► regenerate affected views once
             ─► save design.json + all .mmd in ONE commit ─► summary (+ remaining findings)
revise(ctx, instruction):  run the pipeline again with the current model and the instruction
             as context, keeping names and IDs where unchanged (P3 replaces this with targeted
             edits and impact analysis)
discuss(ctx, message):  answer from decisions, model and requirements; no changes
```

Each stage gets the requirements, the earlier stages' output and (on revise) the current model.
Operations added by the behaviour stage are merged into the classes before the checks.

## Changes to other modules

- `artifact-store`: allow `design/design.json` (kind `DIAGRAM`, so it belongs to the design
  phase); spec and tests updated.
- `web-shell`: the Diagrams tab lists the decision log under the diagrams (title, decision,
  alternatives, affected elements as trace links); `agents.py` uses `DesignAgent` (stand-ins
  remain for code, tests, deployment).

## Public interface

```python
# aise.phases.design
class DesignAgent(PhaseAgent): phase = Phase.DESIGN; draft; revise; discuss
class DesignModel(BaseModel): ...                       # see above
def load_model(workspace: Workspace) -> DesignModel | None: ...
def render(model: DesignModel) -> dict[str, str]: ...   # path → Mermaid text
def element_index(model: DesignModel) -> dict[str, dict[str, str]]: ...
                                         # view → {Mermaid id: element address}, click targets (P3)
def check(model: DesignModel, requirements: RequirementsDoc,
          files: Mapping[str, str] | None = None) -> list[Finding]: ...
```

`DesignModel` and `load_model` are the contract for P3 (refinement), P4 (codegen), P5 (tests
from sequences) and P7 (drift).

## Acceptance Criteria

1. From approved requirements, `draft` produces `design/design.json` and every view in one
   commit; the design phase goes to `in_review`.
2. Every functional requirement is listed by at least one use case; use cases carry stable
   `UC-n` IDs assigned by code.
3. Rendering is deterministic and valid Mermaid for all five view types (checked by structural
   tests and once in the browser checklist); names with spaces/quotes/Mermaid keywords are
   sanitised; a malicious label cannot inject directives.
4. Rendered views carry `@trace` tags so `where("REQ-n")` reaches use cases and classes, and
   `where("UC-n")` reaches the sequence diagram.
5. Each check rule flags a crafted model and passes a clean one.
6. Findings from checks or the critic lead to exactly one regeneration of the affected views;
   remaining findings appear in the summary.
7. Decisions are recorded with `D-n` IDs and affected elements; `discuss("why …")` receives the
   decision log and answers without changing anything.
8. `revise` keeps class names and `UC-n`/`D-n` IDs that did not change.
9. `design/design.json` is accepted by the store and belongs to the design phase (stale/drift
   rules apply).
10. The web app uses `DesignAgent`; the Diagrams tab shows rendered views and the decision log.
11. Live eval (`-m live`): for the three showcase requirement sets, the design has no error
    findings after review; a report in `docs/eval/` lists classes, use cases, sequences,
    decisions, findings, calls and time.

## Project Structure

```
src/aise/phases/design/
├── __init__.py        → DesignAgent, DesignModel, load_model, render, check
├── model.py           → the Pydantic design model + load/save helpers
├── render.py          → model → Mermaid views (sanitised, deterministic, trace tags)
├── checks.py          → consistency rules
├── ids.py             → UC-n / D-n assignment (shares the policy with requirements)
└── agent.py           → pipeline, review round, revise, discuss
src/aise/prompts/design/{usecases,domain,behaviour,architecture,critic,discuss}.md
tests/phases/design/   → model, render (incl. hostile names), checks, agent flows, eval
```

## Testing Strategy (module-specific)

- Pure tests for render (golden snippets per view, determinism, sanitising hostile names) and
  every check rule.
- Agent flows with `ScriptedLLM` (one completion per stage + critic + regenerations).
- Integration: approved requirements → workflow → design phase in review; trace index reaches
  use cases, classes and sequences; web Diagrams tab shows decisions.
- Live eval for the showcase cases; coverage of `src/aise/phases/design/` ≥ 90 %.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** derive every view from `design.json`; sanitise model text before rendering; keep
  IDs and names stable on revise; record significant decisions.
- **Ask first:** changing the `DesignModel` shape (P3, P4, P5, P7 depend on it); adding view
  types.
- **Never:** let the LLM write Mermaid directly into the views; save views that do not come
  from the saved model; drop decisions silently.

## Success Criteria

- All acceptance criteria covered (3 partly and 11 live); `ruff`, `mypy --strict` clean.
- In the web app, approving the todo requirements and starting the design phase shows five
  rendered diagrams with consistent names, and "Why is Task an entity?" in the chat gets an
  answer that cites a recorded decision.

## Open Questions

None.
