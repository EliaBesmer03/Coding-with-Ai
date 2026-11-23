# Spec: maintenance (P7)

Status: **implemented** (2026-11-23); showcase changes (AC 11) pending · see [Implementation notes](#implementation-notes-2026-11-23)

Module id: `maintenance` · Depends on: `testing`, `deployment`, `design-refinement` (and through
them on every earlier module) · Package: `src/aise/phases/maintenance/` · Inherits stack,
commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Source and assumptions

Checked against `Project-Requirements-2026.pdf` (P7, C2, C5, C6, section 10) and the lecture
"Deployment and Maintenance" (case study 4):

1. P7 must let the developer come back with a **change request, a bug report or a new
   requirement** and propagate it through requirements, diagrams, code, tests and deployment.
2. P7 must keep **diagrams aligned with code**: detect divergence (for example after a hand edit)
   and offer to fix it **in either direction**.
3. C2 is shown by "one change of each kind (requirement, design, code) … and which artefacts were
   updated". The report must explain how synchronisation works and where it fails.
4. The lecture's maintenance discipline is the model for a change: classify it (ISO/IEC/IEEE
   14764: corrective, preventive, adaptive, additive, perfective, emergency), state the version
   impact (PATCH/MINOR/MAJOR), for a bug **reproduce → failing test → fix → keep the test**, and
   **align the design in the same change**. Agents must not skip these steps.
5. Everything needed already exists per phase: P1 revise, P3 design proposals (typed edits), P4
   code proposals, P5 regeneration/runs/diagnosis/hand-off, P6 verify/regenerate/drift, workflow
   stale marking and `drift_suspected`, the trace index. P7 **orchestrates and detects**; it does
   not write artefacts itself, so every change still goes through the owning phase agent, its
   checks and the developer's approval.

## Objective

1. **Drift**: a deterministic, model-free report of where code, design, traces and deployment
   disagree, each item with repair directions.
2. **Repair in either direction**: *design follows code* (deterministic design edits computed from
   the code, offered as a normal P3 proposal) or *code follows design* (a precise P4 revision
   instruction built from the findings).
3. **Change propagation**: a change record that classifies the request, chooses the earliest
   affected phase, and then walks the stale phases in order, one developer-approved step at a
   time, until requirements, design, code, tests and deployment are approved again.
4. **Change report**: for each change, which artefacts and trace ids were updated in which phase,
   what was approved by whom, and what drift remains.

## Scope

In scope: code ↔ class/sequence/component drift, trace drift, deployment drift (reused from P6),
the two repair directions, the three change kinds (requirement, design, code) plus bug reports,
the change record and report, a Maintenance tab, orchestrator tools, one maintenance change per
showcase.

Out of scope: automatic multi-phase changes without developer approval; concurrent changes (one
open change per project); drift for use-case/deployment diagrams beyond what P6 reports; renames
inferred from code (a renamed class appears as remove + add); release management beyond a
suggested version bump.

## Architecture decisions

| Topic | Decision |
|---|---|
| Place in the workflow | P7 is **not** a sixth gated phase. It is a cross-cutting module used by new workflow actions and orchestrator tools; phases keep their order and gates. |
| Who writes artefacts | Only the existing phase agents. P7 produces instructions, typed design edits and records. |
| Drift detection | Pure and deterministic: P4 alignment checks (design → code), a reverse comparison (code → design: classes, public attributes/operations, signatures not in the design), trace index issues, and `deployment_drift`. No model. |
| Design follows code | Deterministic `DesignEdit`s (`add_class`, `add_attribute`, `update_operation`, `remove_operation`, …) from the AST diff, stored as a **design proposal**; accepting uses `RefiningDesignAgent.accept` unchanged. |
| Code follows design | `CodeAgent.revise` with an instruction rendered from the findings (no free text from a model). |
| Change intake | One `maintenance-intake` agent (reasoning) classifies a free-text request: kind (requirement / design / code / bug), ISO 14764 category, earliest affected phase, version impact, per-phase instructions, and for a bug the reproduction (input, expected, observed). Ask instead of guessing when the request is ambiguous. |
| Propagation | `Change` record in `.aise/changes/CHG-n.json`. "Continue" revises the next stale phase with its instruction; the developer reviews, accepts and approves each phase as today. Order: requirements → design → code → tests → deployment. |
| Bugs | Corrective changes start in **tests**: P5 adds a regression test from the reproduction and runs it; the change only continues when that test **fails for the reported reason**; then P5's diagnosis is handed to P4, the fix is verified by re-running the full suite, and design alignment is checked. |
| Evidence | The change report is computed from git history between the change's start and end commits, grouped by phase, plus the trace ids those files carry, plus drift before/after. |

## Components

```text
src/aise/phases/maintenance/
├── __init__.py
├── models.py     # DriftItem/CodeDrift, Change, ChangeStep, ChangeReport
├── drift.py      # code_design_drift(workspace, adapter) -> CodeDrift (pure)
├── sync.py       # design_edits_from_code(...) -> list[Edit]; code_instruction(findings) -> str
├── intake.py     # intake agent output model + deterministic validation
├── changes.py    # change record store, next step, change report from git history
└── agent.py      # MaintenanceAgent: intake, continue, sync actions (no artefact writes)
src/aise/prompts/maintenance/intake.md
src/aise/web/maintenance.py + templates/partials/maintenance.html  # Maintenance tab
```

Workflow additions (additive): `start_change(text)`, `continue_change()`,
`sync_design_from_code()`, `sync_code_from_design()`, `drift()`; orchestrator tools `check_drift`
and `start_change` (no approve/accept capability, as today).

### Drift items

`CodeDrift(in_sync, items)`; each item: `layer` (`design_code`, `code_design`, `trace`,
`deployment`), `subject` (`class:X`, `class:X.op`, file path, node), `message`, `finding_rule`,
`repair` (subset of `design_follows_code`, `code_follows_design`, `regenerate_deployment`,
`reverify`). `drift_suspected` in the workflow state is cleared once a sync is accepted or the
drift report is empty.

### Change record

`Change`: id, text, kind, category, version impact, earliest phase, per-phase instructions,
reproduction (bugs), status (`open`, `needs_input`, `done`, `abandoned`), start/end commit,
steps (phase, action, outcome, commit, approved_by). Stored with the workflow state; at most one
open change.

## Acceptance criteria

1. A hand edit that adds a public method or attribute to a designed class, or a new class, shows up
   as `code_design` drift; removing a designed operation shows up as `design_code` drift; no model
   is called and nothing changes on disk.
2. "Design follows code" produces a design proposal whose typed edits make the class diagram match
   the code; after accepting it the drift report for those items is empty and the diagrams render.
3. "Code follows design" sends a deterministic instruction listing the findings to P4 and results
   in a P4 proposal; after accepting it the P4 alignment checks pass.
4. A **requirement change** (new acceptance criterion or new requirement) runs requirements →
   design → code → tests → deployment, one approved step at a time; the change report lists the
   updated artefacts per phase and the trace ids they carry.
5. A **design change** starts at design and propagates to code, tests and deployment the same way.
6. A **code change** by hand is detected as drift and repaired in the direction the developer
   chooses; tests and deployment are re-run.
7. A **bug report** is classified corrective with a reproduction; a regression test is generated
   and must fail for the reported reason before any fix is proposed; after the fix the full suite
   passes and the regression test stays in the suite.
8. Intake asks focused questions for ambiguous requests instead of guessing; it never approves,
   accepts or writes artefacts.
9. Every change records its ISO 14764 category and suggested version impact; the change report
   shows them.
10. The Maintenance tab shows drift (grouped, with both repair buttons where applicable), the open
    change with its next step, and finished change reports; all text is escaped.
11. Each showcase has one documented maintenance change (requirement for todo-cli, design for
    library-web, code hand edit for group-chat) with its change report under `docs/eval/`.
12. Default tests (scripted LLM, fake sandbox) cover `phases/maintenance` at least 85 %; ruff,
    format and strict mypy are green.

## Testing strategy

Pure tests for drift and design-edit synthesis on the three showcases (inject hand edits into
copies of the stored source); scripted-LLM integration tests through a real workflow (as in P6)
for intake, propagation, both sync directions and the bug flow; a web story test; one live run per
showcase (ask first: API cost).

## Boundaries

- **Always:** route every artefact change through the owning phase agent and its checks; keep the
  developer's approval for each phase; record what changed.
- **Ask first:** changing phase order or gates; adding a sixth phase state; automatic chaining of
  steps without developer action.
- **Never:** write artefacts from P7 directly; auto-approve; silently drop a drift item; claim a
  bug is fixed without the regression test failing first and passing after.

## Decisions (2026-11-23)

1. "Continue" never approves: the developer clicks Approve for every phase, even when the phase
   agent reports no change.
2. The version bump is only suggested in the change record and report; `pyproject.toml` is not
   changed by P7.

## Implementation notes (2026-11-23)

Implemented in `src/aise/phases/maintenance/` (drift, sync, changes, propagation, actions), the
Maintenance tab (`src/aise/web/maintenance.py`, `routes/maintenance.py`) and two additive
workflow methods (`propose`, `clear_drift_suspicion`). Tests: `tests/phases/maintenance/`
(real workflows, scripted intake, stand-in phase agents) and `tests/web/test_maintenance_story.py`;
P7 coverage 89 %.

Measured on the stored showcases: all three are in sync after approval. group-chat's approved code
already contained twelve public elements the class diagram does not show (for example
`HttpTranslationApi` and several `User` operations); they are reported as **accepted at approval**,
not as new drift. Exceptions and private classes are treated as implementation details. A hand edit
to todo-cli (changed signature, new operation, new class) yields exactly three drift items, and
"design follows code" turns them into three typed P3 edits after which no drift remains.

Deviations from this specification:

- **Orchestrator tools** `check_drift` and `start_change` are not added: the workflow layer must
  not import a phase module. The Maintenance tab is the entry point; the orchestrator still
  routes ordinary change requests to the earliest phase as before.
- **Renames** in code are reported as remove + add (as specified), so "design follows code" for a
  renamed class removes and re-adds it.
- **Trace drift** covers dangling tags in `src/` and `tests/`; requirements without code or tests
  are visible in the existing trace view, not as drift items.
