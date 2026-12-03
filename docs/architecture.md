# Architecture

This document describes how `aise` is built: which agents exist, what each one is responsible
for, which tools and models they use, how they communicate, and how artefacts are stored and
kept in sync. Module-level contracts are in the `SPEC-*.md` files; the module index is
[CAPABILITY-MAP.md](../CAPABILITY-MAP.md).

## 1. Overview

```mermaid
flowchart LR
    dev([Developer])

    subgraph UI["web (FastAPI + HTMX)"]
        overview[Overview<br/>phase tiles · traceability table]
        page[Phase page<br/>Next step card · artefacts · conversation]
        composer[Composer<br/>ask · change · answer]
        actions[Approve · Accept/Discard · one-click fixes]
    end

    subgraph WF["workflow"]
        orch[[Orchestrator agent<br/>project-level questions]]
        gates{{Phase state machine<br/>+ approval gates}}
    end

    subgraph PH["phase agents"]
        p1[P1 Requirements]
        p2[P2 Design + P3 Refinement]
        p4[P4 Code]
        p5[P5 Tests]
        p6[P6 Deployment]
        p7[P7 Maintenance<br/>change intake · drift]
    end

    subgraph CORE["agent-core"]
        runner[AgentRunner<br/>tool loop · structured output<br/>bounded parallel calls]
        llm[LLMClient<br/>LiteLLM · model chain]
    end

    store[(Workspace<br/>git repo per project<br/>+ trace index)]
    sandbox[[Docker sandbox]]
    models[(LLM provider)]

    dev --> overview & page & composer & actions
    composer -- "phase page" --> gates
    composer -- "overview: question" --> orch
    composer -- "overview: change" --> p7
    actions --> gates
    orch -- tools --> gates
    p7 -- "one phase revision per step" --> gates
    gates --> p1 & p2 & p4 & p5 & p6
    p1 & p2 & p4 & p5 & p6 & p7 --> runner --> llm --> models
    p1 & p2 & p4 & p5 & p6 <--> store
    p5 & p6 --> sandbox
    overview & page <--> store
```

There are three kinds of agents:

1. **Phase agents** (`phases/*`): one per phase. Each is deterministic Python control flow that
   calls several narrow LLM agents (3–6 per phase) and validates their output with
   deterministic checks. On a phase page the composer talks to its phase agent directly:
   *ask* goes to the phase's discussion agent and changes nothing, *change* becomes a revision
   (a proposal the developer accepts or discards), *answer* answers the phase's open questions.
2. **Orchestrator agent** (`workflow/orchestrator.py`): answers project-level questions asked on
   the overview and routes them to the right phase. Its tools (`get_status`, `ask_phase`,
   `change_phase`, `answer_questions`, `trace`) are the edges to the phase agents. It has
   **no tool to approve a phase and no tool to write files**.
3. **Maintenance intake** (P7): a change typed on the overview becomes a change record whose
   steps are ordinary phase revisions, one developer approval at a time.

Approval is always a UI action reserved for the developer (human-in-the-loop checkpoint). What
the developer should do next is not decided by an LLM: the **Next step card** of every page is
computed deterministically from the phase state, the last error, open questions, pending
proposals and the latest test or deployment evidence (`web/nextstep.py`), and offers one
primary action, for example *Let aise fix the tests* when a failure diagnosis blames the tests.

Every LLM agent has the four parts of an agent: **instructions** (a Markdown prompt in
`src/aise/prompts/`), **tools** (registered Python functions), **memory** (the phase
conversation and the approved artefacts in the workspace) and **a loop** (`AgentRunner`:
model → tool calls → results → model, bounded by `max_steps`).

We chose deterministic control flow around small agents instead of one autonomous agent per
phase: the order of steps (draft → check → critique → revise) is known in advance, and fixing it
in code makes runs reproducible, testable with a scripted fake LLM and cheaper. The LLM decides
*content*, not *workflow*.

## 2. Agents

All agents are `AgentSpec(name, prompt, role)`. The prompt is a Markdown file in
`src/aise/prompts/`, and the role selects a model chain from `config/models.toml`.

| Phase | Agent | Role | Responsibility |
|---|---|---|---|
| — | `orchestrator` | reasoning | Route chat to a phase: ask, change, answer questions, trace |
| P1 | `requirements-analyst` | reasoning | Find blocking ambiguities and ask instead of guessing |
| P1 | `requirements-writer` | reasoning | Write structured requirements with IDs |
| P1 | `requirements-critic` | reasoning | Review for precision, completeness, testability |
| P1 | `requirements-agent` | reasoning | Discuss the document with the developer |
| P2 | `design-usecases` | reasoning | Actors and use cases from requirements |
| P2 | `design-domain` | reasoning | Classes, attributes, relations |
| P2 | `design-behaviour` | reasoning | Sequence diagrams per use case |
| P2 | `design-architecture` | reasoning | Components and deployment nodes |
| P2 | `design-critic` | reasoning | Cross-diagram review (missing classes, uncovered requirements) |
| P2 | `design-agent` | reasoning | Explain choices, propose alternatives |
| P3 | `design-planner` | reasoning | Turn a change request into edits on the design model |
| P3 | `design-reviewer` | reasoning | Self-review of the design and improvement proposals |
| P4 | `code-planner` | reasoning | File/module plan derived from the class and component diagrams |
| P4 | `code-writer` | coding | Write the code for the plan |
| P4 | `code-reviewer` | reasoning | Check code against design and requirements |
| P4 | `code-editor` | coding | Apply targeted fixes after review or developer feedback |
| P4 | `code-discuss` | reasoning | Explain the generated code |
| P5 | `test-planner` | reasoning | Test scenarios from use cases and sequence diagrams |
| P5 | `test-writer` | coding | Write pytest suites for the plan |
| P5 | `test-reviewer` | reasoning | Review tests for strength and trace coverage |
| P5 | `test-editor` | coding | Repair tests or propose code fixes |
| P5 | `test-diagnostician` | reasoning | Explain failures and decide whether test or code is wrong |
| P5 | `test-discuss` | reasoning | Discuss results with the developer |
| P6 | `deploy-planner` | reasoning | Requirement-backed smoke probes, README notes, developer-accepted deviations (topology itself is derived deterministically from the deployment diagram) |
| P6 | `deploy-reviewer` | reasoning | Semantic gaps: unreflected NFRs, weak probes, misleading README |
| P6 | `deploy-diagnostician` | reasoning | Explain a failed Docker verification and decide which phase owns the fix |
| P6 | `deploy-discuss` | reasoning | Explain why a service, port, volume or variable exists |
| P7 | `maintenance-intake` | reasoning | Classify a change, bug or new requirement (ISO 14764 category, version impact, earliest phase, per-phase instructions, bug reproduction) |

### Pipeline inside a phase (example: P2 design)

```mermaid
flowchart LR
    req[(approved<br/>requirements.md)] --> uc[use cases] --> dom[domain] --> beh[behaviour] --> arch[architecture]
    arch --> merge[merge + assign IDs]
    merge --> checks{deterministic checks}
    checks -- findings --> critic[design-critic]
    critic -- earliest affected stage --> uc
    checks -- ok --> render[render Mermaid views] --> commit[(commit to workspace)]
```

The LLM never writes Mermaid directly. Agents produce a typed `DesignModel`
(`design/design.json`); the `.mmd` diagrams are rendered from it. That keeps all diagrams
consistent with each other by construction, which is what makes P3's "update all diagrams
consistently" tractable.

### Pipeline inside a phase (example: P5 tests)

```mermaid
flowchart LR
    inputs[(approved requirements,<br/>design, code)] --> plan[test-planner<br/>scenarios per use case]
    plan --> write["test-writer ×N<br/>one per test file (parallel)"]
    write --> checks{static checks<br/>+ mypy against src}
    checks --> review["test-reviewer ×N<br/>(parallel)"]
    review -- blocking errors --> edit["test-editor ×N<br/>(parallel, one repair)"]
    review -- ok --> run[[pytest in Docker]]
    edit --> run
    run -- failures --> diag[test-diagnostician<br/>product or test defect?]
    diag --> card[Next step card:<br/>Send to code · Let aise fix the tests]
```

### Parallel calls

Calls that do not depend on each other run concurrently through `AgentRunner.gather`, bounded by
`limits.parallel_calls` (default 4; 1 restores strictly sequential calls): in P5 one writer,
reviewer and editor call per test file; in P4 one reviewer call per component, and the
components of one dependency level are generated together (a component only sees the contracts
of the levels before it). Results keep their input order, so validation, logs and the scripted
test LLM see the same sequence as before. Token cost is unchanged; the wait shrinks with the
number of files or components.

## 3. Models

| Role | Used for | Model (2026-12) | Reasoning effort |
|---|---|---|---|
| `reasoning` | requirements, design, reviews, diagnosis, orchestration | DeepSeek v4.1 flash (OpenRouter) | low |
| `coding` | code and test writing/editing | DeepSeek v4.1 flash (OpenRouter) | medium |
| `fast` | short summaries and classifications | DeepSeek v4.1 flash (OpenRouter) | low |

Each role maps to an ordered chain of LiteLLM model names (the course provider is OpenRouter with
a daily budget; GPT-6.2 Sol on the same key is configured as fallback). `LLMClient` walks the
chain: models without a key are skipped, transient errors are retried with backoff, and an
overloaded or timed-out model is put on a cool-down and the next one is tried. Structured output
is validated with Pydantic; invalid JSON triggers a bounded repair round.

Writers and editors of code and tests reason longer (`medium`) than planners and reviewers: with
`low` everywhere the habit-tracker walkthrough saw repeated detail errors (a read-only id
assigned, swapped constructor arguments). The per-call timeout is 600 s, measured over 581 live
calls (median 29 s, p95 148 s, p99 397 s).

Model choices and their history are documented in [config/models.toml](../config/models.toml)
and in the evaluation reports ([docs/eval/](eval/)), which record the model, number of calls,
tokens and duration of every live run.

## 3a. Checks: what blocks and what advises

Every LLM step is followed by deterministic checks. Which of them may **stop** a phase was
decided from measurements, not intuition: over the expenses, habit-tracker and tic-tac-toe
walkthroughs, structure and trace rules stopped a phase 13 times and found one real defect,
while the test runs stopped 8 times and found seven real defects (and mypy would have reported
three of them already in P4, in under a second). The rule since then:

> **Block only what is provably broken or unsafe; make everything else visible and repairable.**

| Blocks the phase | Advises (warning, shown, one-click repair) |
|---|---|
| Code or tests that do not parse | Code deviates from the class or sequence diagram (`sequence-call`, `operation-signature`, …) |
| Type errors that crash at run time (mypy: missing attribute or argument, wrong project class, read-only property), in code **and** in tests checked against the code | Missing or dangling trace tags (completed automatically where possible) |
| Unsafe code: `eval`/`exec`, shell, dynamic imports, embedded secrets, paths outside the project | Test style (`shared-state`, `module-side-effect`, weak assertions, private API) |
| Design contradictions no code can satisfy: component cycles, logic hosted in the browser, an external system without a local interface | Opinions of LLM reviewers (marked "reviewer, not verified") |
| Red tests, a weakened test oracle, a test revision that breaks a passing test | Plan references that do not resolve (dropped instead of refused) |

Where aise can fix something itself it does so without an LLM: interaction trace ids are added
to the code, a `uvicorn` entrypoint gets `--host 0.0.0.0 --port <port>` in the container
command. Failures are handled **per unit**, not all or nothing: one rejected failure diagnosis
falls back to *unknown* for its own group only, a correct test fix is accepted when the changed
tests pass and nothing new fails (older failures stay recorded and diagnosed), and code with a
remaining error is kept and fixed in place instead of being thrown away.

P7 drift detection reads the same checks without the advisory downgrade, so every deviation
between design and code is still detected; the overview lists it (see §5).

## 4. Communication

- **Developer ↔ phase agent:** the composer on a phase page (ask, change, answer) and one-click
  actions on the Next step card. Each phase keeps its own conversation
  (`.aise/conversations/<phase>.jsonl`).
- **Developer ↔ orchestrator:** project-level questions on the overview. The orchestrator answers
  with text plus the list of actions it took (`ask_phase`, `change_phase`, `answer_questions`,
  `trace`).
- **Workflow ↔ phase agents:** a `PhaseContext` (approved upstream artefacts, the phase
  conversation, the current developer message) in, a `PhaseOutcome` (commit, questions or a
  proposal) out. Phase agents never call each other; they read each other's **approved
  artefacts** from the workspace. Hand-offs between phases are explicit developer actions on
  persisted evidence: *Send to code* turns a P5 failure diagnosis into a P4 revision, *Ask the
  design to change* turns a P4 refusal into a P2 revision.
- **Agents → UI:** every LLM call and tool call emits an `AgentEvent`, which is streamed to the
  browser via server-sent events and written to `.aise/logs/agents.jsonl` in the workspace
  (model, tokens, duration).

## 5. Artefacts, versioning and traceability

Each project is a git repository under `workspaces/<project>/`:

```
requirements.md              P1   REQ-… IDs
design/design.json           P2   typed design model (source of truth)
design/*.mmd                 P2   rendered Mermaid views (use case, class, sequence-*, component, deployment)
src/…  pyproject.toml        P4   code, with trace tags back to design elements
tests/…                      P5   tests, tagged with the use cases / requirements they check
deploy/…                     P6   Dockerfile, compose file, start script
.aise/                       workflow state, conversations, proposals
```

Every write goes through a path allowlist (`store/paths.py`) and becomes a commit with an author
(`developer` or the agent name). The **trace index** (`store/trace.py`) links IDs across
artefacts, so the UI can navigate requirement → diagram element → code → test and back, and can
list uncovered or dangling IDs.

The **overview** shows it for the whole project: a table of every requirement with ✓/– for
design, code and tests (each id opens the trace drawer with the exact files and lines), and below
it the places where the code deviates from the approved design, with *Align the code with the
design* as one request to P4. Traceability is therefore shown and repairable rather than
enforced by stopping a phase (see §3a).

### Phase states and change propagation

```mermaid
stateDiagram-v2
    [*] --> not_started
    not_started --> working: start (predecessor approved)
    working --> needs_input: agent has blocking questions
    needs_input --> working: developer answers
    working --> in_review: draft ready
    in_review --> working: developer asks for a change
    in_review --> approved: developer approves
    approved --> stale: an upstream phase changed
    in_review --> stale: an upstream phase changed
    needs_input --> stale: an upstream phase changed
    stale --> working: revise on new upstream
    stale --> approved: developer re-approves
```

- A phase can only start or be approved when its predecessor is approved.
- A change to the artefacts of phase *k* marks every later phase that already has output
  (needs input, in review or approved) as **stale**, with the commit and files that caused it.
- A hand edit to code, tests or deployment additionally marks the approved design as
  **drift suspected**. This is the hook for P7 drift detection.
- Design changes in P3 are **proposals**: nothing is committed until the developer accepts.
- **P7 maintenance** sits across the phases: it detects code ↔ design drift deterministically
  (P4 alignment checks plus the reverse comparison) and repairs it in either direction — *design
  follows code* as typed P3 edits computed from the AST, *code follows design* as a P4 revision.
  A change request becomes a change record (`.aise/changes/CHG-n.json`) whose steps are ordinary
  phase revisions, one developer approval at a time; the change report lists the artefacts and
  trace ids updated per phase.

## 6. Tools and execution safety

| Tool / component | Used by | Purpose |
|---|---|---|
| Python adapter (`ast`) | P4, P5, trace index | Extract classes, methods and calls from code |
| mypy (in process, no code executed) | P4, P5 | Type-check generated code, and generated tests against that code, before anything runs |
| Docker sandbox | P5, P6 | Run generated tests and apps: no network by default (P6: internal network without internet), non-root, read-only root FS, CPU/memory/pid limits, labelled resources always torn down |
| Deployment renderers + checks | P6 | Dockerfile, compose, start scripts rendered from a typed plan; restricted Dockerfile parser, compose allowlist, consistency matrix design ↔ runtime ↔ artefacts |
| pytest + coverage reports | P5 | Typed test results, line/branch coverage |
| Mutation runner | P5 | Inject controlled bugs to prove that tests can fail |
| Workspace/git | all | Versioned artefacts, diffs, history |

Tools are in-process Python functions registered with the agent runner. MCP was considered as a
stretch goal; the tool registry is shaped so MCP tools could become ordinary `Tool`s.

**Why not MCP (yet):** MCP standardises how agents discover and call tools, which matters when
tools are shared across agents or vendors. Here every tool is used by exactly one in-process
agent, and local MCP servers usually run with the full privileges of the hosting process. In-process
tools let every call pass through the same path allowlist, workflow gates and Docker sandbox, so
there is a single place where permissions are enforced.

## 7. Deployment of aise itself

Where does the LLM run, and which data leaves the developer's machine?

```mermaid
flowchart LR
    subgraph laptop["Developer laptop (trust boundary)"]
        browser["Browser<br/>UI: HTMX + Mermaid"]
        subgraph server["aise server (Python, uvicorn on 127.0.0.1)"]
            app["FastAPI app + agents"]
        end
        ws[("workspaces/&lt;project&gt;<br/>git repo per project")]
        subgraph docker["Docker engine"]
            sbx["sandbox containers<br/>(no network)"]
        end
    end
    llm[["LLM provider (external)<br/>OpenRouter → DeepSeek / GPT"]]

    browser -->|"HTTP on localhost: chat, edits, approvals"| app
    app -->|"SSE: agent events"| browser
    app -->|"files, git commits"| ws
    app -->|"docker CLI: workspace copy mounted"| sbx
    app -->|"HTTPS: prompts with requirements, design, code, test output"| llm
```

- Everything runs on the developer's laptop. The server binds to `127.0.0.1` only and refuses
  requests whose `Host` is not localhost (DNS rebinding) or that come from another origin.
- **The only data that crosses the boundary** is what goes to the LLM provider: the agent
  prompts, which contain the project's requirements, design model, source code and test output.
  API keys stay in `.env`, are never written to logs (secrets are redacted from agent events)
  and never reach the model.
- A fully local alternative is Ollama: zero egress, but noticeably slower and weaker on the
  long structured outputs that design and code generation need (see `config/models.toml`).

## 8. Security

Agents act, so a wrong action has already happened before anyone reads it. The main risks from
the OWASP Top 10 for LLM applications and how `aise` limits them:

| Risk | Where it applies | Mitigation |
|---|---|---|
| Prompt injection (direct or via artefacts) | Requirements text, code comments and test output are fed back to agents | Agents return Pydantic-validated structured output, not free actions; every action they can take is a narrow tool; nothing is applied without passing deterministic checks |
| Excessive agency | Orchestrator and phase agents | No approve tool; no generic file-write or shell tool; phase changes need developer approval; agent loops are bounded by `max_steps` |
| Improper output handling | Generated paths, code and diagrams | Every path goes through an allowlist (`store/paths.py`, no `..`, no symlink escape, no `.git`); generated code and tests only run in Docker; the UI uses a strict Content-Security-Policy (`script-src 'self'`) |
| Untrusted code execution | P5/P6 run generated code | Containers without network, non-root, read-only root filesystem, no capabilities, memory/CPU/pid limits; no container means no run (never a fallback to the host) |
| Sensitive information disclosure | Agent logs, error messages | Secrets redacted from events; `.env` gitignored; errors shown to the developer are sanitised |
| Unbounded consumption | Long structured runs | Per-call timeout, bounded retries and repair rounds, cool-down for failing models; tokens per call are logged |

## 9. Known limits

See the evaluation reports and the walkthrough notes ([docs/eval/](eval/)) for measured
behaviour. In summary:

- **Python only.** There is one language adapter; generated projects are Python CLIs, libraries
  or web apps (server-rendered). A design that puts logic in the browser (TypeScript,
  `localStorage`) cannot be generated and is now refused in the design.
- **Green tests do not prove a requirement.** Tests are derived from the same design as the code,
  so they share its mistakes. In the tic-tac-toe walkthrough the design kept the score in the
  browser, the code faked that with server memory, all 41 tests used the same memory and passed,
  and the deployment had no volume to check; only trying the app by hand showed that the score
  was lost on restart.
- **Static type checks have limits.** A test helper without type hints (`def f(game):`) is
  invisible to mypy; such errors still surface only when the tests run.
- **P5 is the slowest phase** (10–35 min per run on the larger projects) because every run
  executes in Docker and failures are diagnosed by a model. Parallel calls shorten the LLM part,
  not the runs.
- P7 drift compares structure (classes, operations, attributes, calls, components), not
  behaviour: a changed method body that keeps its signature is not drift.
- P6 never exercises external APIs during verification (no internet); an external API is
  configured but untested, recorded as `external-not-exercised`.
- A fast, low-cost model (the course budget) makes more detail errors than a frontier model;
  most of them are caught by the type checks and the test runs, at the cost of extra rounds.
- **Larger projects find new limits in aise itself.** The group-chat showcase (17 requirements,
  13 diagrams, 1 278 lines, 65 tests) completed P1–P7 only after five aise fixes that the smaller
  projects never needed: a test that left a thread blocked kept the whole pytest run alive
  until the suite time-out (now: a hard exit after the reports are written and a 60 s limit per
  test); one weakened assertion threw away a whole test revision (now: only the weakened tests
  are restored, with their imports); and failures that a revision did not cause blocked its
  accept (now: they are re-run once without the revision and tolerated if they fail there too).
- **Provider outages stop a phase.** When the model does not answer, the phase shows a red
  card with *Try again*; nothing is lost, but an unattended run waits. A long run also needs the
  machine to stay awake (`caffeinate -i` on macOS); a laptop that sleeps pauses Docker and the
  LLM calls with it.
