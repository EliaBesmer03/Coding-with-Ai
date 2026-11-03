# Spec: design-refinement (P3)

Module id: `design-refinement` · Depends on: `design` (and through it `requirements`,
`workflow`, `artifact-store`) · Package: `src/aise/phases/refinement/` · Inherits stack,
commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Design is not done in one shot (P3). The developer points at a diagram element, comments,
asks for a change or names a problem; aise proposes a **consistent change across all
diagrams**, shows its impact, and applies it only when the developer accepts. On request aise
also reviews its own design and proposes improvements (missing classes, unclear
responsibilities, uncovered requirements, duplicated decisions), each acceptable on its own.

This is the first half of C2 ("a change in the design is reflected …"): every change is a
small, explained set of model edits; the views are re-rendered from the one model, so they
cannot contradict each other; later phases become stale through the existing workflow rules.

## Decisions (approved 2026-11-03)

| Topic | Decision |
|---|---|
| Change mechanism | **Edit operations.** A planner agent returns a list of typed edits (`rename_class`, `add_attribute`, `remove_use_case`, …). Code applies them to `DesignModel` and propagates renames everywhere (relations, sequences, components, decisions, types). Unchanged parts stay byte-identical. Replaces P2's "run the pipeline again" `revise`. |
| Commenting | **Click on the diagram element.** Clicking a class, use case, actor, component, node or sequence participant in the rendered diagram opens a comment box with the element address (e.g. `class:Task`) filled in; the box offers *Ask* (discuss) and *Request change* (refine). No Mermaid `click` directives (they stay forbidden); plain JS listeners on the SVG. |
| Confirmation | **Proposal, then accept.** A change is first a *proposal*: edits, explanation, impact (changed elements, changed views, affected requirements, phases that will become stale) and a before/after view of each changed diagram. *Accept* commits it; *Discard* changes nothing. |
| Self-review | **On request, checks always.** Deterministic checks run after every change (free). The LLM review runs on a *Review design* button and returns suggestions; each suggestion is an independent option of one proposal and can be accepted on its own. |
| Proposals are generic | The workflow gains proposals (pending per phase, stored in `.aise/proposals/<phase>.json`) so P7 can reuse them for repairs. Proposals store **edits, not files**: accepting re-applies the edits to the current model, so several review suggestions can be accepted one after another. |
| Hand-edited `.mmd` views | Still out of scope (import of hand edits belongs to P7). Editing `design/design.json` by hand stays possible and is validated. |

## Edit operations (`edits.py`, Pydantic, discriminated by `op`)

```python
# actors and use cases
AddActor(actor)                 RenameActor(old, new)           RemoveActor(name)
AddUseCase(name, actors, requirements, description="")         # code assigns UC-n
UpdateUseCase(id, name=None, actors=None, requirements=None, description=None)
RemoveUseCase(id)
# classes
AddClass(cls)                   RenameClass(old, new)           RemoveClass(name)
UpdateClass(name, stereotype=None, description=None, requirements=None)
AddAttribute(class_name, attribute)        UpdateAttribute(class_name, name, attribute)
RemoveAttribute(class_name, name)
AddOperation(class_name, operation)        UpdateOperation(class_name, name, operation)
RemoveOperation(class_name, name)
AddRelation(relation)           RemoveRelation(source, target, kind)
# behaviour and architecture
SetSequence(sequence)           RemoveSequence(name)            # whole sequence: steps are ordered
SetComponent(component)         RenameComponent(old, new)       RemoveComponent(name)
SetNode(node)                   RemoveNode(name)
# rationale
AddDecision(title, context, decision, alternatives, consequences, elements, requirements)
UpdateDecision(id, …same fields optional…)  RemoveDecision(id)    # code assigns D-n
```

`apply(model, edits) -> Applied(model, effects, errors)`, pure:
- **Renames propagate:** `RenameClass` updates relations, sequence participants and step
  ends, constructor messages (`Task(…)`), component class lists, decision elements
  (`class:Old` → `class:New`) and attribute/parameter/return types (whole-word, so
  `list[Task]` → `list[TodoItem]`). `UpdateOperation` with a new name rewrites `call` steps
  to that class (`old(` → `new(`). Same for actors, components, use cases (IDs never change).
- **Removals cascade only structurally:** removing a class drops its relations and component
  memberships; references in sequences or decisions are **not** silently deleted, they become
  check findings the planner must resolve in the same proposal.
- An edit that names something that does not exist is an **error** (`effects` lists what each
  edit did, `errors` what could not be done); errors are never applied partially: an edit
  either applies completely or not at all.
- IDs: new use cases/decisions get IDs by the P2 policy (`assign_design_ids`), at apply time.

## Agents and flow

| Agent (prompt) | Produces |
|---|---|
| planner (`refinement/plan`) | `EditPlan{edits, explanation}` for an instruction, optionally focused on an element; records a decision (`AddDecision`) for significant changes |
| reviewer (`refinement/review`) | `Suggestions[{title, rationale, finding, edits}]` (max 5), the critic of P2 extended with "duplicate or contradicting decisions" |
| discuss | unchanged from P2 (`design/discuss`), now with the focused element named |

```
refine(ctx, instruction, focus?):
    model, requirements ─► planner ─► apply ─► checks (P2 rules + new ones)
      └─ errors or new error findings? ─► planner once more with them ─► apply ─► checks
    ─► Proposal(option: edits + explanation + impact + remaining findings)     (no commit)
review(ctx):  model, requirements, check findings ─► reviewer ─► each suggestion is applied
              to a copy (invalid ones dropped and reported) ─► Proposal(options …)
accept(ctx, proposal, option):  re-apply that option's edits to the CURRENT model
              ─► errors? refuse ("no longer applies") ─► save design.json + views in ONE commit
```

At most 2 planner calls per change, 1 reviewer call per review.

### New checks (added to `design.checks`)

| Rule | Finding |
|---|---|
| `duplicate-decision` | two decisions with the same normalised title, or the same elements and a near-identical decision text (warning, stage: none → reviewer/planner) |
| `orphan-element` | an actor in no use case, or a component no node hosts while nodes exist (warning) |

### Impact (`impact.py`, pure)

`impact(before, after, requirements, states) -> Impact`: changed elements (added / changed /
renamed / removed, as element addresses), changed view paths (comparing `render` before and
after), requirements whose design elements changed (via use cases and class requirements),
and the phases that will become stale on accept (approved phases after design).

## Changes to other modules

- **workflow:** `Proposal{id, phase, summary, created, base_sha, options[ProposalOption{title,
  explanation, impact_text, payload: dict}]}`; `PhaseOutcome.proposal`; `PhaseState.proposal_id`
  (pending); UI actions `accept_proposal(phase, option)` and `discard_proposal(phase)` (never
  orchestrator tools, like approve); `approve` is refused while a proposal is pending; a
  phase agent may implement `accept(ctx, proposal, option) -> PhaseOutcome` and
  `review(ctx) -> PhaseOutcome`; the orchestrator's `change_phase` tool now reports "proposal
  ready, waiting for the developer".
- **artifact-store:** system path `.aise/proposals/<phase>.json` (save_system allowlist).
- **design:** `revise` delegates to the refinement agent (web uses `RefiningDesignAgent`);
  `render` also returns an element index (`element_index(model) -> {view: {mermaid id:
  element address}}`) for the click targets; the two new check rules.
- **web-shell:** Diagrams tab: click-to-comment box (*Ask* / *Request change*); a proposal
  panel with explanation, impact, one MergeView per changed view, *Accept* / *Discard* per
  option; *Review design* button; status rail shows "proposal pending".

## Public interface

```python
# aise.phases.refinement
class RefiningDesignAgent(DesignAgent): revise; review; accept   # draft/discuss from P2
def apply(model: DesignModel, edits: list[Edit]) -> Applied: ...
def impact(before: DesignModel, after: DesignModel, requirements: RequirementsDoc,
           states: Mapping[Phase, PhaseState]) -> Impact: ...
Edit = Annotated[AddActor | RenameActor | … , Field(discriminator="op")]
```

## Acceptance Criteria

1. `apply` implements every edit type; each has a test with a before/after model; an edit on
   a missing element is an error and changes nothing.
2. `RenameClass("Task", "TodoItem")` updates relations, sequences (participants, step ends,
   constructor calls), components, decisions and types (`list[Task]`); the rendered views
   contain no `Task` identifier any more and all trace tags stay valid.
3. Unchanged elements are untouched: applying edits to one class leaves every other view file
   byte-identical (render before/after comparison).
4. `refine` returns a proposal and commits nothing; the proposal shows edits, explanation,
   changed elements, changed views and the phases that will become stale.
5. Edit errors or new error findings lead to exactly one more planner call with them; what
   remains is listed in the proposal.
6. `accept` commits `design.json` + changed views in one commit; approved code/tests phases
   become stale through the workflow; `discard` changes no file.
7. Accepting re-applies edits to the current model: two review suggestions can be accepted one
   after another; a suggestion that no longer applies is refused with a reason.
8. `approve` is refused while a proposal is pending; neither accept nor discard is an
   orchestrator tool.
9. `review` returns at most 5 suggestions as options of one proposal; invalid ones are dropped
   and reported; the new checks `duplicate-decision` and `orphan-element` flag crafted models.
10. Web: clicking a class in the class diagram opens the comment box with `class:<Name>`;
    *Request change* creates a proposal shown with a side-by-side diff per changed view;
    *Accept* updates the diagrams (HTTP story test + browser checklist).
11. Live eval (`-m live`): one change request per showcase design (rename + attribute,
    new use case, changed external integration) gives an applicable proposal without error
    findings; a report in `docs/eval/` lists edits, changed views, calls and time.

## Project Structure

```
src/aise/phases/refinement/
├── __init__.py      → RefiningDesignAgent, apply, impact, Edit types
├── edits.py         → edit operation models (discriminated union)
├── apply.py         → apply edits, rename propagation, effects and errors
├── impact.py        → impact of a change (elements, views, requirements, stale phases)
└── agent.py         → refine (plan → apply → checks → once more), review, accept
src/aise/prompts/refinement/{plan,review}.md
src/aise/workflow/proposals.py → Proposal models, persistence
tests/phases/refinement/  → apply per edit, renames, impact, agent flows, eval
```

## Testing Strategy (module-specific)

- Pure tests for every edit type and every propagation path (renames, cascades); property:
  `apply(model, [])` is the identity; render-based check that untouched views stay identical.
- Agent flows with `ScriptedLLM`: plan → proposal, plan with errors → one repair, review with
  invalid suggestion, accept/discard, sequential accepts.
- Workflow tests for proposals (pending, accept, discard, approve refused, persistence across
  `Workflow.open`).
- Web: HTTP story (request change → proposal panel → accept → views changed); the element
  index for click targets; SVG clicking in the browser checklist.
- Live eval for the three showcase designs; coverage of `src/aise/phases/refinement/` ≥ 90 %.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** change the design only through edits applied by code; show a proposal before
  committing; keep IDs and untouched elements stable; record a decision for significant
  changes; re-check after every change.
- **Ask first:** new edit types that change the `DesignModel` shape; letting agents accept
  proposals.
- **Never:** commit a proposal without the developer's accept; silently delete references
  (sequences, decisions) when removing an element; let an agent write Mermaid or
  `design.json` text directly.

## Success Criteria

- All acceptance criteria covered (10 partly and 11 live); `ruff`, `mypy --strict` clean.
- Demo (C2): in the todo showcase, click `class:Task`, request "rename to TodoItem and add a
  priority", see the proposal with five changed views side by side, accept it, and see the
  approved code phase become stale.

## Open Questions

None.
