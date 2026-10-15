# Tasks: agent-core

Plan: [plan.md](plan.md) · Spec: [SPEC-agent-core.md](../../../SPEC-agent-core.md)
Every task also has to clear the project-wide bar: tests pass, `ruff` and `mypy --strict` clean,
no unrelated changes.

---

## Task 1: Project scaffold and minimal agent run (no tools)

**Description:** Set up the Python project (uv, pyproject, lint/type/test tooling, `.gitignore`,
`.env.example`) and the thinnest end-to-end path: `AgentRunner.run()` sends system prompt +
task to an `LLMClient` and returns the final answer. Includes the core types (`Message`,
`Completion`, `ModelRole`, `AgentSpec`, `AgentResult`, `AgentEvent`), the `ScriptedLLM` fake
and the `EventSink` with `start` / `model_call` / `message` / `finish` events.

**Acceptance criteria:**
- [x] `uv sync` installs; `uv run pytest` runs with zero network access and no keys
- [x] With `ScriptedLLM` returning one text completion, `run()` returns it as `AgentResult.output`
- [x] Events arrive in order `start → model_call → message → finish`, all with the same `run_id`

**Verification:**
- [x] `uv run pytest tests/core -q`
- [x] `uv run ruff check . && uv run mypy src`
- [x] `.env` is in `.gitignore`

**Dependencies:** None

**Files likely touched:** `pyproject.toml`, `.gitignore`, `.env.example`,
`src/aise/core/{__init__,types,runner,testing}.py`, `tests/core/test_agent_runner.py`

**Estimated scope:** M

---

## Task 2: LiteLLM client with model chain and fallback

**Description:** `LiteLLMClient` implements `LLMClient` on top of `litellm.acompletion`,
loading role → chain from `config/models.toml` and keys from `.env`. It translates between our
types and LiteLLM's (including tool calls), retries each model `retries_per_model` times, skips
models whose key is missing, moves down the chain on failure and emits `fallback` events.

**Acceptance criteria:**
- [x] Primary fails (rate limit / auth / timeout) → next model is used and a `fallback` event names both models and the reason
- [x] Model with missing key is skipped without an exception; all models fail → `ModelUnavailableError` listing every attempt
- [x] A LiteLLM response containing tool calls is converted to our `Completion` with `ToolCall`s (tested with recorded responses)

**Verification:**
- [x] `uv run pytest tests/core/test_llm_client.py -q` (litellm monkeypatched)
- [x] Manual: `uv run python -c` one-liner against Ollama (`ollama_chat/qwen3.6:27b`, the locally installed model) returns text

**Dependencies:** Task 1

**Files likely touched:** `src/aise/core/llm.py`, `src/aise/core/config.py`,
`config/models.toml`, `tests/core/test_llm_client.py`

**Estimated scope:** M

---

## Checkpoint A: after Tasks 1–2
- [x] All tests pass, `ruff` + `mypy` clean
- [x] One live call works (Ollama at minimum)
- [x] Review with human before proceeding (user continued the build)

---

## Task 3: Tool calling loop

**Description:** Add `Tool` and `ToolSpec` (JSON schema derived from the Pydantic args model)
and extend `run()` into a loop: model requests tool → args validated → handler awaited →
result sent back → repeat until a plain answer. Unknown tools, invalid args and handler
exceptions are returned to the model as error results. Exceeding `max_steps` raises
`MaxStepsExceededError` with the partial transcript. Emits `tool_call` / `tool_result` events.

**Acceptance criteria:**
- [x] Scripted run "call tool `add(2,3)` → answer" returns the answer, and the handler received validated args
- [x] Unknown tool / invalid args / raising handler → error tool result goes back to the model; run continues
- [x] A model that never stops calling tools raises `MaxStepsExceededError` after `max_steps`

**Verification:**
- [x] `uv run pytest tests/core/test_agent_runner.py tests/core/test_tools.py -q`

**Dependencies:** Task 1

**Files likely touched:** `src/aise/core/tools.py`, `src/aise/core/runner.py`,
`src/aise/core/errors.py`, `tests/core/test_tools.py`, `tests/core/test_agent_runner.py`

**Estimated scope:** M

---

## Task 4: Prompt files

**Description:** `AgentSpec.prompt` resolves to `src/aise/prompts/<name>.md`; `run()` renders
it with `**prompt_vars` (`string.Template`) as the system message. Missing file or missing
variable fails at run start, before any model call.

**Acceptance criteria:**
- [x] `prompt="demo/echo"` loads `prompts/demo/echo.md` and substitutes `${project_name}`
- [x] Missing file → `PromptNotFoundError`; missing variable → `PromptVariableError`; no model call made in either case

**Verification:**
- [x] `uv run pytest tests/core/test_prompts.py -q`

**Dependencies:** Task 1

**Files likely touched:** `src/aise/core/prompts.py`, `src/aise/prompts/demo/echo.md`,
`src/aise/core/runner.py`, `tests/core/test_prompts.py`

**Estimated scope:** S

---

## Task 5: Structured output with repair retries

**Description:** `run_structured(agent, task, output=Model)` runs the loop, then parses the
final answer as JSON into `Model`. On a validation error it sends the error back to the model
and retries up to `structured_repair_retries`; after that it raises `StructuredOutputError`
carrying the last raw output and validation errors.

**Acceptance criteria:**
- [x] Valid JSON on the first try → typed instance returned
- [x] Invalid, then valid → instance returned; the repair message contained the validation error
- [x] Invalid on every attempt → `StructuredOutputError` after exactly `1 + structured_repair_retries` attempts

**Verification:**
- [x] `uv run pytest tests/core/test_structured.py -q`

**Dependencies:** Task 3

**Files likely touched:** `src/aise/core/runner.py`, `src/aise/core/structured.py`,
`tests/core/test_structured.py`

**Estimated scope:** S

---

## Checkpoint B: after Tasks 3–5
- [x] Acceptance criteria 2–6 of SPEC-agent-core covered by tests
- [x] All tests pass, `ruff` + `mypy` clean
- [x] Review with human before proceeding (user continued the build)

---

## Task 6: JSONL event log and per-step accounting

**Description:** `JsonlEventSink` appends every `AgentEvent` to a log file (one JSON per
line); a `FanOutSink` lets UI and log listen at the same time. `AgentResult` gets per-step
model, prompt/completion tokens and duration, filled from `Completion.usage`. Errors emit an
`error` event before the exception propagates. Secrets never appear in events.

**Acceptance criteria:**
- [x] A run with a tool call produces a JSONL file whose lines parse back into `AgentEvent`s, in order
- [x] `AgentResult.steps` lists model, tokens and duration per model call; totals add up
- [x] A failing run logs an `error` event; an API key in the environment never appears in the log

**Verification:**
- [x] `uv run pytest tests/core/test_events.py -q`

**Dependencies:** Task 1 (integrates with 3 if done)

**Files likely touched:** `src/aise/core/events.py`, `src/aise/core/runner.py`,
`src/aise/core/types.py`, `tests/core/test_events.py`

**Estimated scope:** S

---

## Task 7: Example script and live smoke tests

**Description:** `examples/hello_agent.py` (~20 lines): one agent, one tool, one structured
output. `tests/core/test_live.py` (marker `live`, skipped by default): one round trip per
role with a trivial tool. Register the `live` marker in `pyproject.toml`.

**Acceptance criteria:**
- [x] `uv run pytest` skips live tests by default; `uv run pytest -m live` runs them
- [x] Example works against Ollama (2026-10-15: 11 s, qwen3.5:9b)
- [ ] … and against a cloud model by editing only `config/models.toml` (pending course API keys)
- [x] Coverage of `src/aise/core/` ≥ 90 % (99 %)

**Verification:**
- [x] `uv run pytest --cov=aise.core --cov-report=term-missing`
- [x] `uv run pytest -m live` against Ollama: 4/4 passed (fast 12 s, reasoning 69 s, coding 63 s on qwen3.6:27b); cloud once keys exist
- [x] Manual: `uv run python examples/hello_agent.py` prints events and a typed result

**Dependencies:** Tasks 2–6

**Files likely touched:** `examples/hello_agent.py`, `tests/core/test_live.py`, `pyproject.toml`

**Estimated scope:** S

---

## Checkpoint C: module complete
- [x] All 9 acceptance criteria of SPEC-agent-core covered by passing tests
- [x] Coverage `src/aise/core/` ≥ 90 % (99 %)
- [x] CAPABILITY-MAP updated
- [ ] Next module specs (`artifact-store`, `python-adapter`) written
- [ ] Human review
