# Implementation Plan: design (P2)

Module: `design` (see [CAPABILITY-MAP.md](../CAPABILITY-MAP.md), spec
[SPEC-design.md](../SPEC-design.md)). Tasks with full acceptance criteria and verification
steps: [todo.md](todo.md). Finished plans: [archive/](archive/).

## Carried over

- [ ] requirements: rerun the two eval cases blocked by Gemini overload/quota
  (`AISE_EVAL_CASES=vague-todo,todo-de`) ([archive](archive/requirements/todo.md)).
- [ ] Human review of artifact-store, python-adapter, workflow, web-shell and requirements
  ([archive](archive/)).
- [ ] web-shell: browser checklist `docs/web-checklist.md` (needs a human in a real browser).
- [ ] UI polish at the end of the project (developer feedback 2026-10-15).
- [ ] Optional: a second free provider (Groq) in the model chains, to survive Gemini overloads.

## Overview

P2 turns approved requirements into a structured design model (`design/design.json`) and five
generated Mermaid views (use case, class, sequence per use case, component, deployment) with
trace tags. Four stage agents build the model (use cases → domain → behaviour → architecture),
deterministic consistency checks plus a critic review it, affected stages are regenerated once,
and a decision log answers "why?". The web app switches its design phase to this agent.

## Dependency Graph

```
Task 1  store: allow design/design.json
Task 2  DesignModel + load/save + UC/D id policy (pure + workspace)
   ├── Task 3  render: model → five Mermaid views (sanitised, deterministic, trace tags)
   └── Task 4  consistency checks (pure)
          │
Task 5  pipeline draft: use cases → domain → behaviour → architecture → merge → ids → save
   │        (needs 1–3; one commit with design.json + views)
   └── Task 6  review round: checks + critic → regenerate affected stages once  (needs 4)
          └── Task 7  revise (stable names/IDs) + discuss (decision log)
                 ├── Task 8  integration: workflow + trace index + web (DesignAgent, decisions panel)
                 └── Task 9  live eval on the three showcase requirement sets
```

Tasks 3 and 4 are independent (parallel) once Task 2 exists.

## Architecture Decisions

- **The model is the only thing agents produce.** Stages return partial models (structured
  output); code merges them, assigns IDs, renders views. No agent writes Mermaid.
- **IDs as in P1:** `UC-n` and `D-n` are assigned by code above the highest number ever used in
  `design.json`'s history; stages refer to existing ones by ID, new ones are numbered.
- **Rendering is a pure function** with golden-snippet tests; identifiers are reduced to
  `[A-Za-z0-9_]`, labels quoted and escaped; Mermaid directives cannot be injected.
- **Checks are pure** over `(DesignModel, RequirementsDoc, rendered files)`; each finding names
  its stage (use cases, domain, behaviour, architecture) so the review round regenerates only
  the affected stages (and the ones after them, which depend on their output).
- **Save in one commit:** `design.json` + every view; stale/drift rules see one design change.
- **Free-tier budget:** each stage is a separate small structured call (5–9 calls per draft);
  tests use `ScriptedLLM`, the live eval is the only real-model run.

## Task List

### Phase 1: Model, views, checks
- [x] Task 1: Allow `design/design.json`
- [x] Task 2: Design model and ID policy
- [x] Task 3: Rendering the five views
- [x] Task 4: Consistency checks

### Checkpoint A: after Tasks 1–4
- [x] AC 3, 4 (render/trace), 5 and 9 covered; `ruff`, `mypy` clean
- [ ] Review with human before continuing

### Phase 2: The agent
- [x] Task 5: Pipeline draft
- [x] Task 6: Review round
- [x] Task 7: Revise and discuss

### Checkpoint B: after Tasks 5–7
- [x] AC 1, 2, 6, 7, 8 covered (ScriptedLLM)
- [ ] Review with human before continuing

### Phase 3: Integration and evaluation
- [x] Task 8: Workflow, trace and web integration
- [x] Task 9: Live eval

### Checkpoint C: module complete
- [x] All 11 acceptance criteria covered (11 by the live eval, 3/3 on 2026-11-03)
- [x] Coverage of `src/aise/phases/design/` ≥ 90 % (99 %)
- [ ] CAPABILITY-MAP updated; next spec (`design-refinement`) written
- [ ] Human review

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Large structured outputs from small/free models fail validation | High | One stage per call with compact schemas; agent-core repair retries; eval shows limits |
| Stages contradict each other (behaviour calls operations the domain lacks) | Med | Behaviour may add operations (merged into classes); `unknown-operation` check; one regeneration |
| Mermaid syntax breaks on unusual names or labels | Med | Sanitising + golden tests + browser checklist; hostile-name tests |
| Free-tier quota exhausted during eval | Med | Eval only for the three showcase cases; `AISE_EVAL_CASES` filter; ask before running |
| P3 later needs a different model shape | Med | `DesignModel` is the contract; changes to it are "ask first" |

## Open Questions

None.
