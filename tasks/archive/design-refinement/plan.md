# Archived Implementation Plan: design-refinement (P3)

Archived when P4 planning started on 2026-11-05. Unresolved review and browser items were
carried into `tasks/plan.md`; archiving does not mark them complete.

Module: `design-refinement` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), spec
[SPEC-design-refinement.md](../../../SPEC-design-refinement.md)). Tasks with full acceptance criteria
and verification steps: [todo.md](todo.md). Finished plans: [archive/](../).

## Carried over

- [ ] design: human review of the module; browser checklist items for P2 in
  `docs/web-checklist.md` ([archive](../design/todo.md)).
- [ ] requirements: rerun the two eval cases blocked by Gemini overload/quota
  (`AISE_EVAL_CASES=vague-todo,todo-de`) ([archive](../requirements/todo.md)).
- [ ] Human review of artifact-store, python-adapter, workflow, web-shell and requirements
  ([archive](../)).
- [ ] web-shell: browser checklist `docs/web-checklist.md` (needs a human in a real browser).
- [ ] UI polish at the end of the project (developer feedback 2026-10-15).
- [ ] Optional: a second free provider (Groq) in the model chains, to survive Gemini overloads.
- [ ] Untracked `showcases/todo-demo/` (created 2026-11-03 via the web app): commit or ignore?

## Overview

P3 lets the developer change the design in small, explained steps: a planner agent returns
typed edit operations, code applies them to `design.json` (renames propagate everywhere), the
checks run, and the result is a **proposal** with impact and before/after diagrams. Only the
developer's *Accept* commits it. A *Review design* button asks a reviewer agent for up to five
improvement suggestions, each acceptable on its own. Proposals are a workflow concept so P7
can reuse them.

## Dependency Graph

```
Task 1  store path .aise/proposals/<phase>.json + Proposal models (workflow/proposals.py)
   └── Task 2  workflow: PhaseOutcome.proposal, pending state, accept/discard, approve refused
Task 3  edit operations + apply (add/update/remove, atomic, errors)           (pure)
   └── Task 4  rename propagation and structural cascades                      (pure)
Task 5  design: new checks (duplicate-decision, orphan-element) + element index (pure)
Task 6  impact: changed elements, views, requirements, stale phases             (needs 3)
          │
Task 7  refine: planner → apply → checks → once more → proposal; accept re-applies
   │        (needs 2, 4, 5, 6; RefiningDesignAgent replaces DesignAgent.revise)
   └── Task 8  review: reviewer → suggestions as options; sequential accepts
          ├── Task 9   web: proposal panel (impact, MergeView per view, accept/discard), review button
          ├── Task 10  web: click-to-comment on SVG elements (Ask / Request change)
          └── Task 11  live eval: one change per showcase design
```

Tasks 1, 3 and 5 are independent; Tasks 9 and 10 are independent once Task 8 exists.

## Architecture Decisions

- **Edits are the only way an agent changes the design.** The planner returns typed edits; code
  applies them atomically (an edit applies completely or not at all) and reports effects and
  errors. No agent writes `design.json` or Mermaid.
- **Proposals store edits, not files.** `ProposalOption.payload` holds the edits; accepting
  re-applies them to the *current* model and refuses with a reason if they no longer apply.
  Sequential review suggestions therefore never go stale just because another was accepted.
- **The workflow owns proposals, the phase agent owns their meaning.** Workflow: storage,
  pending state, accept/discard actions, gating. Agent: `accept(ctx, proposal, option)` turns
  a payload into a commit. Accept/discard are UI actions only (like approve).
- **Package `src/aise/phases/refinement/`** depends on `design`; `RefiningDesignAgent`
  subclasses `DesignAgent` (draft and discuss unchanged). The web app switches to it.
- **Budget:** ≤ 2 planner calls per change, 1 reviewer call per review; tests use
  `ScriptedLLM`; the live eval is the only real-model run (ask before running).

## Task List

### Phase 1: Foundations
- [x] Task 1: Proposal storage and models
- [x] Task 2: Proposals in the workflow
- [x] Task 3: Edit operations and apply
- [x] Task 4: Rename propagation and cascades
- [x] Task 5: New checks and element index
- [x] Task 6: Impact of a change

### Checkpoint A: after Tasks 1–6
- [x] AC 1, 2, 3, 8 and the check part of 9 covered; `ruff`, `mypy` clean
- [ ] Review with human before continuing

### Phase 2: The agent
- [x] Task 7: Refine and accept
- [x] Task 8: Review suggestions

### Checkpoint B: after Tasks 7–8
- [x] AC 4, 5, 6, 7, 9 covered (ScriptedLLM)
- [ ] Review with human before continuing

### Phase 3: Web and evaluation
- [x] Task 9: Proposal panel and review button
- [x] Task 10: Click-to-comment on diagram elements
- [ ] Task 11: Live eval

### Checkpoint C: module complete
- [ ] All 11 acceptance criteria covered (10 partly in the browser checklist, 11 live)
- [ ] Coverage of `src/aise/phases/refinement/` ≥ 90 %
- [ ] CAPABILITY-MAP updated; next spec (`codegen`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| The planner returns edits in the wrong shape or for missing elements | High | Discriminated union with small models; repair retries in agent-core; apply errors go back to the planner once |
| Rename propagation misses a place (e.g. a type string, a decision) | High | One test per propagation path; render-based test that no old identifier remains; trace index must stay without dangling refs |
| Mermaid SVG ids change between Mermaid versions, so clicks find no element | Med | Element index from our own identifiers; match on the id prefix Mermaid uses per diagram type; pinned Mermaid version; browser checklist |
| Proposals and hand edits interleave (developer edits while a proposal is pending) | Med | Accept re-applies edits to the current model; errors refuse the accept with a reason |
| Free-tier quota during the eval | Med | Eval reuses stored showcase designs (no P2 calls); `AISE_EVAL_CASES` filter; ask before running |

## Open Questions

None.
