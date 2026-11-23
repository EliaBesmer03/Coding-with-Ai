# Spec: workflow

Module id: `workflow` · Depends on: `agent-core`, `artifact-store` (+ wires `python-adapter`)
Package: `src/aise/workflow/` · Inherits stack, commands, style, testing and boundaries from
[SPEC.md](SPEC.md).

## Objective

`workflow` is the conductor of the environment. It owns the **phases** a developed project
goes through, the **gates** where the developer approves before the system moves on, and the
**orchestrator agent** that turns the developer's free-text chat into work for the right
phase agent. It also wires the foundations together (store + adapter + agent runtime) so
phase modules and the UI get one object to talk to.

It is the main evidence for:
- **C1** (phases connected: requirements drive design, design drives code and tests),
- **C2** (a change marks exactly the affected downstream phases as stale; hand edits are
  noticed),
- **C3** (developer stays in control: approvals only by the developer, errors never crash
  the session, everything the agents do is visible as events),
- **C4** (a real multi-agent system: an LLM orchestrator delegates to phase agents via tools).

**Consumers:** `web-shell` (the only UI), all phase modules (they implement `PhaseAgent` and
receive a `PhaseContext`).

## Decisions (approved 2026-10-15)

| Topic | Decision |
|---|---|
| Phase flow | **Forward with gates + stale marking.** A phase starts only when its predecessor is approved. A later change to an upstream artefact marks downstream phases with reviewable output (`needs_input`, `in_review`, `approved`) `stale`; they must be re-reviewed. |
| Routing | **Orchestrator agent + fixed UI actions.** Buttons (start, approve, regenerate) call the workflow directly. Free chat goes to an orchestrator LLM agent whose tools delegate to phase agents. **Approving is never a tool**: only the developer approves. |
| State | **In the workspace, committed.** `.aise/workflow.json` (phase states) and `.aise/conversations/<phase>.jsonl` are committed; every approval is a commit by the developer, so the git history tells the whole story and the export contains it. |

## Phases and statuses

| Phase id | Covers | Artefacts (ArtifactKind) |
|---|---|---|
| `requirements` | P1 | REQUIREMENTS |
| `design` | P2 + P3 (the refinement loop runs inside this phase before approval) | DIAGRAM |
| `code` | P4 | CODE |
| `tests` | P5 | TEST |
| `deployment` | P6 | DEPLOYMENT |

P7 (maintenance) is not a gate: once a phase is approved, change requests and hand edits are
handled through the orchestrator and the stale/drift marks below.

```
            start                 agent done               approve (developer)
not_started ──────► working ─────────────────► in_review ─────────────────────► approved
                      ▲  │ questions                ▲ │ revise/chat change              │
                      │  └──────► needs_input ──────┘ └────────► working ◄────────────────┤ revise
                      │            (developer answers)                                    │
                      └──────────────────────────── stale ◄── upstream artefact changed ──┘
```

- **Gate:** `start(p)` needs the previous phase `approved` (not `stale`).
- **Stale:** a commit that changes artefacts of phase *k* marks every phase after *k* that has
  reviewable output (`needs_input`, `in_review` or `approved`) as `stale`, with the reason (commit
  sha, files). A stale phase is revised or re-approved. (Amended 2026-11-18: drafts still in
  review were previously left approvable after an upstream change.)
- **Approval guard:** a phase agent may implement `validate_approval`; the code phase re-runs its
  deterministic design-alignment checks against the current design immediately before approval.
- **Drift suspected:** a change to code, tests or deployment by **hand** (adopted from the
  working tree) also sets `drift_suspected` on the approved phases *before* it (e.g. design
  after a code edit). `maintenance` later checks and repairs; `workflow` only records it.
- **Proposals (P3, 2026-11-03):** a phase agent may answer a revision with a *proposal*
  instead of a commit (`PhaseOutcome.proposal`). The workflow stores it in
  `.aise/proposals/<phase>.json` (with the state, one commit) and sets `proposal_id`. Only the
  developer accepts an option (`accept_proposal`, which calls the agent's `accept` and then
  applies the stale rules) or discards it; neither is an orchestrator tool. `approve` is
  refused while a proposal is pending. Accepted options are removed; the proposal disappears
  with its last option.
- **Errors:** if an agent fails (model unavailable, invalid output, Docker missing), the phase
  returns to its previous status with `last_error`; the session continues.

## Contract for phase modules

```python
# aise.workflow
class Phase(StrEnum):
    REQUIREMENTS = "requirements"; DESIGN = "design"; CODE = "code"
    TESTS = "tests"; DEPLOYMENT = "deployment"

class ConversationEntry(BaseModel):       # exact persisted JSONL provenance
    role: Literal["user", "assistant"]
    content: str
    author: str
    at: datetime

class PhaseContext:                      # what a phase agent gets for one operation
    workspace: Workspace                 # artefacts, history, trace index
    runner: AgentRunner                  # LLM agents (events already wired)
    adapter: LanguageAdapter             # code model, tests, Dockerfile template
    conversation: list[Message]          # this phase's chat history (for agent context)
    conversation_entries: list[ConversationEntry]  # same entries with author/time provenance
    developer: Author                    # exact developer identity for provenance checks
    author: Author                       # who the agent commits as, e.g. "design-agent"

class PhaseOutcome(BaseModel):
    summary: str                         # shown to the developer: what was produced and why
    commit: Commit | None                # artefacts saved by the agent (None if nothing changed)
    questions: list[str] = []            # non-empty → phase goes to needs_input
    proposal: Proposal | None = None     # a change waiting for the developer (nothing committed)

class PhaseAgent(Protocol):
    phase: Phase
    async def draft(self, ctx: PhaseContext) -> PhaseOutcome: ...
    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome: ...
    async def discuss(self, ctx: PhaseContext, message: str) -> str: ...     # no changes

class Reviews(Protocol):                  # agents that review their own artefacts (P3)
    async def review(self, ctx: PhaseContext) -> PhaseOutcome: ...

class AcceptsProposals(Protocol):         # agents that answer revisions with proposals
    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome: ...

@runtime_checkable
class GuardsApproval(Protocol):           # optional deterministic final gate (proposed by P5)
    def validate_approval(self, ctx: PhaseContext) -> None: ...
```

**Additive P5 approval guard (proposed 2026-11-06):** immediately before `approve` changes
state, the workflow checks whether that phase's agent implements runtime-checkable
`GuardsApproval`. If it does, `validate_approval` runs synchronously with a fresh
`PhaseContext`. Returning permits the normal approval; raising `GateError` is a normal gate
refusal, leaves status and artefacts unchanged, and reaches the web shell as the existing
readable `409` response. Any other exception follows the existing phase-failure handling and is
not converted into approval. The hook may read workspace/conversation data and call pure adapter
analysis only; it must not invoke `ctx.runner`, execute code, write, commit or access external
tools, and is never exposed to the orchestrator. This addition becomes approved together with
`SPEC-testing.md`; existing agents remain unchanged.

**Additive P5 conversation provenance (proposed 2026-11-06):** for every phase revision,
question answer or discussion, the workflow creates and appends the developer's full
`ConversationEntry` **before** constructing `PhaseContext`. `conversation` preserves the existing
model-facing history from before the current request, because that request is already passed as a
separate agent argument. `conversation_entries` exposes the exact committed plus pending JSONL
entries, including the current request with author and timestamp, for deterministic provenance
checks. The same pending entry is persisted unchanged with the operation outcome (or failure
state), so an agent never hashes a representation that differs from git. Existing agents may
ignore the two additive context fields.

## Public interface (for web-shell)

```python
class Workflow:
    @classmethod
    def create(cls, root: Path, name: str, description: str,
               agents: Mapping[Phase, PhaseAgent], ...) -> "Workflow": ...
    @classmethod
    def open(cls, root: Path, agents: Mapping[Phase, PhaseAgent], ...) -> "Workflow": ...

    def status(self) -> WorkflowStatus: ...                 # per phase: status, approved sha/by/at,
                                                            # stale reason, drift flag, last error
    def subscribe(self, sink: Callable[[WorkflowEvent], None]) -> Callable[[], None]: ...

    async def start(self, phase: Phase) -> PhaseOutcome: ...
    async def revise(self, phase: Phase, instruction: str) -> PhaseOutcome: ...
    async def approve(self, phase: Phase, author: Author | None = None) -> Commit: ...
    def proposal(self, phase: Phase) -> Proposal | None: ...
    async def accept_proposal(self, phase: Phase, option: int) -> PhaseOutcome: ...
    async def discard_proposal(self, phase: Phase) -> None: ...
    async def review(self, phase: Phase) -> PhaseOutcome: ...   # agent implements Reviews (UI only)
    async def ask(self, phase: Phase, message: str) -> str: ...   # discuss directly, no changes
    async def chat(self, message: str, focus: Phase | None = None) -> ChatReply: ...
    async def sync_hand_edits(self) -> Adoption | None: ...  # adopt + stale/drift marks
    async def save_edit(self, changes: list[FileChange]) -> Commit: ...  # UI edits, same rules
```

`create/open` wire the defaults: `Workspace` with the `PythonAdapter` as code/test trace
extractor, `create_runner()` from `config/models.toml` with events fanned out to subscribers
and to `.aise/logs/agents.jsonl` (gitignored). Tests inject fakes for agents, runner, adapter.

`WorkflowEvent` = `{kind: "phase" | "agent" | "commit" | "stale" | "error" | "proposal", phase,
payload, at}`;
agent-core's `AgentEvent`s are forwarded as `kind="agent"`.

Errors: `WorkflowError` (base), `GateError` (start/approve not allowed in the current state,
message says why), `WorkflowBusyError` (an operation is already running for this workspace).

## Orchestrator agent

An `agent-core` agent (`prompt="workflow/orchestrator"`, role `reasoning`) that answers the
developer's chat. Its tools (and only these):

| Tool | Does |
|---|---|
| `get_status` | phase statuses, open questions, stale/drift marks |
| `ask_phase(phase, message)` | `PhaseAgent.discuss`: explain a choice, answer "why?" |
| `change_phase(phase, instruction)` | `revise` that phase (allowed when started); downstream approved phases become stale |
| `answer_questions(phase, answers)` | continue a phase in `needs_input` |
| `trace(id)` | where a requirement/use case/element is realised (trace index), for "show me REQ-2" |

There is **no approve tool and no tool that writes files directly**; artefacts change only
through phase agents. The chat reply lists which tools ran so the UI can show it ("I asked the
design agent to add a Priority enum; tests and deployment are now stale").

## Persistence

- `.aise/workflow.json`: `{version, phases: {id: {status, approved_sha, approved_by,
  approved_at, stale_reason, drift_suspected, last_error, questions}}}`.
- `.aise/conversations/<phase>.jsonl` and `orchestrator.jsonl`: one message per line
  (`role`, `content`, `author`, `at`).
- Every status change is committed by the system author `aise` ("design → in review"),
  together with the conversation lines written since the last commit; **approvals are
  committed by the developer** ("Approve design (diagrams at 1a2b3c4)").
- **Change to `artifact-store`:** a `Workspace.save_system(files, author, reason)` for exactly
  these paths (`.aise/workflow.json`, `.aise/conversations/*.jsonl`). The agent-facing `save`
  allowlist stays unchanged, so LLM output still cannot touch `.aise/`.

## Acceptance Criteria

1. `Workflow.create` starts with all phases `not_started`, commits `.aise/workflow.json`;
   `Workflow.open` restores the same status after a restart.
2. Gates: `start(design)` before requirements are approved raises `GateError` with the reason;
   `approve` is only possible from `in_review`; after approving requirements, `start(design)`
   works.
3. Lifecycle with fake phase agents: `start` → `working` → `in_review` (events emitted in order);
   `approve` creates a commit by the developer author and records `approved_sha/by/at`.
4. Clarifying questions: a draft that returns questions puts the phase in `needs_input`;
   `chat("…answers…")` routes them via the orchestrator (`answer_questions`) and the phase
   returns to `in_review`.
5. Stale: a commit that changes `requirements.md` after design and code were approved marks
   design and code `stale` with the commit sha and file; requirements itself stays approved
   when it was revised and re-approved.
6. Hand edits: editing `src/` by hand and calling `sync_hand_edits` adopts the change as a
   developer commit, marks approved `tests`/`deployment` stale and sets `drift_suspected` on
   approved `design`.
7. Orchestrator (with `ScriptedLLM`): a "why?" question calls `ask_phase`; a change instruction
   calls `change_phase` → `PhaseAgent.revise`; the tool list contains no approve/write tool.
8. Failure: a phase agent raising `ModelUnavailableError` (or `SandboxUnavailableError`) leaves
   the phase in its previous status with `last_error`, emits an `error` event, and the next
   operation works.
9. Concurrency: a second operation while one is running raises `WorkflowBusyError`.
10. Conversations are persisted per phase and committed. The current developer entry is appended
    before context construction and appears unchanged in provenance-preserving
    `ctx.conversation_entries`; the backward-compatible `ctx.conversation` remains prior history,
    and `ctx.developer` identifies the current entry's expected author.
11. Wiring: `Workflow.open` uses the Python extractor (trace index lists code elements) and
    forwards agent events to subscribers and to `.aise/logs/agents.jsonl`.
12. `save_system` accepts only the two system paths; `save` still rejects `.aise/**`.
13. An agent without `GuardsApproval` approves unchanged. A guard that returns permits approval;
    one that raises `GateError` yields a readable refusal and changes no state/artefact; another
    exception follows normal failure handling. The orchestrator receives no approval tool.

## Project Structure

```
src/aise/workflow/
├── __init__.py        → Phase, PhaseAgent, PhaseContext, PhaseOutcome, Workflow, errors
├── phases.py          → Phase order, statuses, transition rules (pure functions)
├── state.py           → WorkflowState model, load/save via Workspace.save_system
├── conversation.py    → per-phase JSONL conversation log
├── orchestrator.py    → orchestrator AgentSpec + tools
└── workflow.py        → Workflow (gates, locking, stale/drift, events, wiring)
src/aise/prompts/workflow/orchestrator.md
tests/workflow/        → fakes for PhaseAgent; ScriptedLLM for the orchestrator
```

## Testing Strategy (module-specific)

- **Pure transition tests** (`phases.py`): every allowed and forbidden transition, stale and
  drift propagation for each phase.
- **Workflow tests** with real `Workspace` (git in `tmp_path`), fake `PhaseAgent`s that write
  artefacts and return scripted outcomes, `ScriptedLLM` for the orchestrator, fake adapter
  where Docker would be needed. No network, no Docker in the default run.
- **Approval-guard tests:** absent/returning/refusing/failing guards and a fresh context snapshot;
  every refusal leaves status, approval metadata and artefacts byte-identical.
- **Conversation-provenance tests:** revisions, answers and discussions expose the current user
  entry before the agent call, preserve author/timestamp bytes through persistence and do not
  change the existing `Message` projection seen by older agents.
- One **live** test (`-m live`): the orchestrator with a real model picks `ask_phase` for a
  "why" question and `change_phase` for a change request.
- Coverage of `src/aise/workflow/` ≥ 90 %.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** approvals only through `approve()` called by the UI with a developer author;
  every status change persisted and committed; agent failures reported, never swallowed.
- **Ask first:** adding orchestrator tools (each widens what free text can trigger); changing
  the phase list or the stale rules (the UI and the report describe them).
- **Never:** give the orchestrator an approve or file-writing tool; let phase agents start a
  phase whose gate is closed; run two operations on one workspace at the same time.

## Success Criteria

- All acceptance criteria covered by passing tests; `ruff`, `mypy --strict` clean.
- A demo script with fake phase agents walks requirements → design → code with approvals,
  changes a requirement through the orchestrator (ScriptedLLM), and prints the stale phases
  and the git history.

## Decisions on former open questions (2026-10-15)

1. **Commit volume:** every status change is a system commit; the history shows the workflow
   step by step (useful for the report and C2/C3).
2. **Orchestrator model role:** `reasoning`.

## Open Questions

None.
