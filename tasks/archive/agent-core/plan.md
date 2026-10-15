# Implementation Plan: agent-core

Module: `agent-core` (see [CAPABILITY-MAP.md](../../../CAPABILITY-MAP.md), spec
[SPEC-agent-core.md](../../../SPEC-agent-core.md)). Tasks with full acceptance criteria and
verification steps: [todo.md](todo.md).

## Overview

Build the shared agent runtime every phase agent will use: a provider-independent LLM client
with fallback (LiteLLM), an agent loop with tool calling, validated structured output,
prompt files and an event stream for the UI. The repo is empty, so Task 1 also sets up the
Python project (uv, pytest, ruff, mypy).

## Dependency Graph

```
Task 1  scaffold + message types + ScriptedLLM + minimal runner (no tools)
   │
   ├── Task 2  LiteLLMClient + model config + fallback        ← highest risk, done early
   │
   ├── Task 3  tool calling loop (+ invalid calls, max steps)
   │      │
   │      └── Task 5  structured output with repair            (uses the loop)
   │
   ├── Task 4  prompt files + variable substitution
   │
   └── Task 6  JSONL event log + per-step accounting
                  │
Task 7  example script + live smoke tests (needs 2–6)
```

Tasks 3, 4 and 6 only depend on Task 1 and can be built in parallel (e.g. split between
the two of you); Task 5 needs Task 3; Task 7 closes the module.

## Architecture Decisions

- **Own message types, not LiteLLM's.** `Message`, `ToolCall`, `Completion` are Pydantic
  models in `aise.core.types`. `LiteLLMClient` translates at the boundary, so the runner and
  `ScriptedLLM` never see provider formats, and tests stay provider-independent.
- **Each slice is vertical from the start.** Task 1 already produces a runnable
  `AgentRunner.run()` (with `ScriptedLLM`); every later task extends that path rather than
  building layers separately.
- **Risk first.** Task 2 (real providers, tool-call format differences, Ollama) comes right
  after the scaffold, so surprises in LiteLLM show up before the runner depends on them.
- **Fallback lives in the client, events in the runner.** The runner asks for a role; the
  client walks the chain and returns the failed models as `Completion.failed_attempts`. The
  runner turns them into `fallback` events (it owns the `run_id`; the client does not).
- **Retry only transient errors** (rate limit, timeout, connection, 5xx). Auth / bad request /
  not found move to the next model immediately.
- **Dependencies added in Task 1** (covered by approving this plan): runtime `litellm`,
  `pydantic`, `python-dotenv`; dev `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, `mypy`.

## Task List

### Phase 1: Foundation
- [x] Task 1: Project scaffold and minimal agent run (no tools)
- [x] Task 2: LiteLLM client with model chain and fallback

### Checkpoint A: after Tasks 1–2
- [x] `uv run pytest`, `ruff`, `mypy` clean
- [x] One live call works for at least one provider (Ollama; cloud pending keys)
- [x] Review with you before continuing (user continued the build)

### Phase 2: Agent capabilities
- [x] Task 3: Tool calling loop
- [x] Task 4: Prompt files
- [x] Task 5: Structured output with repair retries

### Checkpoint B: after Tasks 3–5
- [x] Acceptance criteria 2–6 of SPEC-agent-core covered by tests
- [x] Review with you before continuing (user continued the build)

### Phase 3: Observability and closing
- [x] Task 6: JSONL event log and per-step accounting
- [x] Task 7: Example script and live smoke tests

### Checkpoint C: module complete
- [x] All 9 acceptance criteria of SPEC-agent-core covered by passing tests
- [x] Coverage of `src/aise/core/` ≥ 90 % (99 %)
- [x] Example script runs against Ollama
- [ ] … and against a cloud model by editing only `config/models.toml` (pending course API keys)
- [x] Update CAPABILITY-MAP (agent-core: done)
- [ ] Spec the next modules (`artifact-store`, `python-adapter`)

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Tool-call formats differ per provider (esp. Ollama/small models) | High | Normalize in `LiteLLMClient` (Task 2); live test per provider in Task 7; fall back to JSON-in-text for models without native tools only if needed (ask first) |
| Course keys arrive late or cover only one provider | Med | All default tests use `ScriptedLLM`; live tests are opt-in; Ollama is free and installed locally |
| LiteLLM version churn / heavy dependency | Med | Pin version in `uv.lock`; all usage in one file (`llm.py`) |
| Python 3.14 on host vs. library support | Low | `requires-python >= 3.12`; pin uv-managed 3.12 if a wheel is missing |
| Small local models loop or ignore tools | Med | `max_steps` + `MaxStepsExceededError` with transcript (Task 3) |

## Open Questions

1. API keys come from the course (providers not yet known). Task 1 ships an `.env.example`
   with entries for all candidate providers; Checkpoint A's live check runs against Ollama
   until the keys arrive, then `config/models.toml` is adjusted to the provided providers.

Resolved: name `aise`; MCP is a stretch goal after `testing` (see SPEC.md → Decisions).
