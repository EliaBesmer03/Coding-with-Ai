# Spec: requirements (P1)

Module id: `requirements` · Depends on: `workflow` (and through it agent-core, artifact-store)
Package: `src/aise/phases/requirements/` · Inherits stack, commands, style, testing and
boundaries from [SPEC.md](SPEC.md).

## Objective

Turn the developer's initial, possibly vague description into a precise, testable
`requirements.md` — and **ask instead of guessing** when the description leaves essential
things open. This is the first real `PhaseAgent`; it replaces the stand-in for the
requirements phase.

It is the main evidence for:
- **P1 / C1:** clarifying questions in the demo, then a structured requirements document the
  developer reviews, edits and approves.
- **C7 (quality):** requirements are measurable and testable, quotes trace back to the
  description, and a small evaluation set turns "quality" into numbers for the report.
- **C4 (multi-agent):** three agents with distinct roles (analyst, writer, critic) cooperate
  inside one phase.

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Clarifying questions | **Blocking first, the rest in the draft.** Questions without which no sensible requirements are possible are asked first and nothing is written. Minor gaps go into the draft's "Open questions". At most two question rounds; after that the writer proceeds and records every remaining unknown as an open question (never a silent assumption). |
| Quality | **Deterministic checks + a critic agent.** The writer revises once using the critic's findings and the check results; whatever remains is shown to the developer, not hidden. |
| Evaluation | **Small eval set** (~6 descriptions, vague to clear, incl. showcase ideas) run with `-m live`; produces a report for the write-up and for comparing local vs. cloud models. |
| Language | Requirements are written in the language of the description (English or German); checks know both. |

## Agents and flow

| Agent (prompt) | Role | Output (structured) |
|---|---|---|
| analyst (`requirements/analyst`) | Find what is essential but unknown: users/roles, platform, core entities, scope boundaries, contradictions. | `Analysis{blocking: list[Question], notes}` where `Question{text, why, options}` |
| writer (`requirements/writer`) | Write or revise requirements from description + answers (+ current document + instruction). | `Draft{requirements: list[RequirementDraft], open_questions}` |
| critic (`requirements/critic`) | Review the draft against the description: missing functionality, ambiguity, untestable or contradicting criteria, missing NFRs. | `Review{findings: list[Finding]}` |

```
draft(ctx):
  analysis = analyst(description, answers so far)
  if analysis.blocking and question_rounds < 2:
      return PhaseOutcome(questions=[q.text …], summary="I need answers first: …")   → needs_input
  draft  = writer(description, answers)
  issues = checks(draft) + critic(draft).findings
  if issues: draft = writer(revise with issues)        # one improvement round
  doc    = assign_ids(draft, previous doc, history)     # stable IDs, deterministic
  commit = workspace.save_requirements(doc)
  return PhaseOutcome(commit, summary incl. remaining issues)                       → in_review

revise(ctx, instruction):
  no requirements yet (answers to blocking questions)  → draft flow with the answers
  otherwise → writer(revise current doc with instruction) → checks + critic → one round → save
discuss(ctx, message): answer about the current requirements (why, alternatives); no changes
```

Answers to questions arrive as the `instruction` of `revise` (the workflow's
`answer_questions` tool quotes the questions) and are also in `ctx.conversation`.

## Deterministic checks (`checks.py`)

| Rule | Flags |
|---|---|
| `vague-term` | Words like *fast, quick, easy, user-friendly, intuitive, simple, efficient, secure, scalable, robust, flexible, modern* / *schnell, einfach, benutzerfreundlich, intuitiv, sicher, skalierbar, robust, flexibel, modern* in title, description or acceptance, unless the same sentence contains a number with a unit or a comparison. |
| `missing-acceptance` | A functional requirement without acceptance criteria. |
| `untestable-acceptance` | Criteria like "works correctly", "is handled", "funktioniert" without an observable outcome. |
| `unknown-source` | A `source` quote that is not found (whitespace/case-insensitive) in the description or the developer's answers: no invented quotes. |
| `duplicate` | Two requirements with the same normalised title. |

Findings have `rule`, `requirement_id`, `message`, `severity` (`error` blocks nothing but is
shown prominently; `warning`).

## ID policy (`assign_ids`)

The LLM never decides IDs. The writer marks requirements as existing (by ID) or new; the code
keeps existing IDs, gives new ones the next free number per prefix (REQ/NFR/CON) above the
**highest number ever used** in `requirements.md`'s history, and never reuses a deleted ID.
An unknown existing ID from the LLM is treated as new.

## Public interface

```python
# aise.phases.requirements
class RequirementsAgent(PhaseAgent):
    phase = Phase.REQUIREMENTS
    def __init__(self, max_question_rounds: int = 2) -> None: ...
    async def draft(self, ctx: PhaseContext) -> PhaseOutcome: ...
    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome: ...
    async def discuss(self, ctx: PhaseContext, message: str) -> str: ...

def check(doc: RequirementsDoc, sources: str) -> list[Finding]: ...       # pure
def assign_ids(draft: Draft, previous: RequirementsDoc | None, used: set[str]) -> RequirementsDoc: ...
```

Wiring: `aise/web/agents.py` uses `RequirementsAgent` for the requirements phase and stand-ins
for the others; the banner names which phases are stand-ins. `aise serve --stand-in` keeps all
stand-ins (fast demo without models).

## Acceptance Criteria

1. Vague description → `draft` returns blocking questions (with why), writes nothing; the phase
   is `needs_input`.
2. Answers (via `revise`/`answer_questions`) → requirements are written and committed; the
   answers are usable as `source`.
3. After two question rounds the writer proceeds even if the analyst still has questions; they
   appear as open questions in the document.
4. Clear description → no blocking questions; a draft with REQ/NFR entries, each functional
   requirement with acceptance criteria; non-blocking gaps under "Open questions".
5. Checks: each rule flags a crafted example and passes a clean one (EN and DE).
6. Review round: when checks or the critic report issues, the writer is called once more with
   them; issues left afterwards are listed in the outcome summary.
7. IDs: revising keeps existing IDs, new requirements continue the numbering above the highest
   ever used, deleted IDs are not reused, invented IDs are replaced.
8. `discuss` answers using the current document and changes nothing.
9. Model failures propagate as exceptions (the workflow turns them into `last_error`); structured
   output errors are retried by agent-core.
10. The web app uses `RequirementsAgent` for P1 (banner lists the remaining stand-ins); a run with
    `ScriptedLLM` goes create → questions → answers → draft → approve over HTTP.
11. Eval (`-m live`): runs all cases, writes `docs/eval/requirements-<date>-<model>.md` with per
    case: asked blocking questions (expected?), number of requirements, rule findings after
    review, invented sources; the vague cases must ask, the clear ones must not.

## Project Structure

```
src/aise/phases/__init__.py
src/aise/phases/requirements/
├── __init__.py        → RequirementsAgent, check, assign_ids
├── models.py          → Question, Analysis, RequirementDraft, Draft, Finding, Review
├── checks.py          → deterministic rules (EN/DE word lists)
├── ids.py             → assign_ids, highest IDs ever used (from history)
└── agent.py           → RequirementsAgent (analyst → writer → checks/critic → writer → save)
src/aise/prompts/requirements/{analyst,writer,critic,discuss}.md
tests/phases/requirements/ → unit tests (ScriptedLLM), checks, ids, eval/ (cases + live runner)
docs/eval/              → eval reports
```

## Testing Strategy (module-specific)

- **Unit (default):** every flow with `ScriptedLLM` scripts for analyst/writer/critic (blocking
  questions, answers, two-round cap, review round, revise, discuss, failures); checks and ID
  policy as pure functions with EN/DE examples; web wiring over HTTP.
- **Live (`-m live`):** the eval set against the configured model; asserts only the hard
  expectations (vague → asks, clear → does not, no invented sources); everything else is
  reported, not asserted.
- Coverage of `src/aise/phases/requirements/` ≥ 90 %.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** ask blocking questions before writing; keep IDs stable via `assign_ids`; show
  remaining findings to the developer; keep prompts in `prompts/requirements/`.
- **Ask first:** changing the requirements file format (store) or the ID policy; adding rules
  that block saving.
- **Never:** let the LLM choose or renumber IDs; invent `source` quotes; hide check findings;
  ask more than two rounds of blocking questions.

## Success Criteria

- All acceptance criteria covered (11 by the live eval); `ruff`, `mypy --strict` clean.
- In the web app, a vague todo description leads to clarifying questions, answers lead to a
  requirements document with testable criteria, and the trace panel shows each requirement's
  source quote.

## Decisions on former open questions (2026-10-15)

1. **Showcase topics (provisional, may still change):** small — todo list (CLI); medium —
   library management with a web front end and database; larger — real-time group chat with
   an external translation API. They serve as eval cases and as the three showcases.

## Open Questions

None.
