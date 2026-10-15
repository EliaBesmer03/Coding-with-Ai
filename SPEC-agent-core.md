# Spec: agent-core

Module id: `agent-core` · Depends on: — · Package: `src/aise/core/`
Inherits stack, commands, style, testing and boundaries from [SPEC.md](SPEC.md).

## Objective

Give every phase agent one shared, provider-independent way to talk to LLMs, call tools,
return validated structured output and report what it is doing. Every other agent in the
system is built on this module, so it must be small, predictable and fully testable
without network access.

**Consumers:** `workflow` and all phase modules (they build agents on it); `web-shell`
(subscribes to agent events for the "what is the agent doing" view).

## Scope

In scope:
- Model configuration: role → ordered model chain (primary + fallbacks) from `config/models.toml`.
- `LLMClient`: async completion via LiteLLM with fallback across the chain, retries, timeouts.
- Tool definition and registry (name, description, Pydantic args model, async handler).
- Agent loop: system prompt + task → model ↔ tool calls until a final answer or `max_steps`.
- Structured output: final answer validated against a Pydantic model, with repair retries.
- Prompt loading from `src/aise/prompts/<name>.md` with variable substitution.
- Event stream (`AgentEvent`) for UI and logs; JSONL run log per project.
- `ScriptedLLM` fake for deterministic tests (part of the public API).

Out of scope: phase-specific agents and prompts, file/git/Docker tools (other modules
provide them as `Tool`s), MCP transport (see Open Questions), conversation memory beyond
one run (the caller passes history in).

## Public Interface (contract for consumers)

```python
# aise.core
class ModelRole(StrEnum):
    REASONING = "reasoning"   # requirements, design, review
    CODING = "coding"         # codegen, test writing, fixes
    FAST = "fast"             # summaries, classification

class LLMClient(Protocol):
    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion: ...

class Tool(BaseModel):
    name: str
    description: str
    args: type[BaseModel]
    handler: Callable[[BaseModel], Awaitable[str]]

class AgentSpec(BaseModel):
    name: str                 # e.g. "requirements-analyst"
    prompt: str               # prompt file name, e.g. "requirements/analyst"
    role: ModelRole
    tools: list[Tool] = []
    max_steps: int = 12

class AgentRunner:
    def __init__(self, llm: LLMClient, events: EventSink | None = None) -> None: ...
    async def run(self, agent: AgentSpec, task: str,
                  history: list[Message] | None = None, **prompt_vars: str) -> AgentResult: ...
    async def run_structured[T: BaseModel](self, agent: AgentSpec, task: str, output: type[T],
                  history: list[Message] | None = None, **prompt_vars: str) -> T: ...

class AgentEvent(BaseModel):  # emitted in order for every run
    run_id: str
    agent: str
    kind: Literal["start", "model_call", "tool_call", "tool_result", "message",
                  "fallback", "error", "finish"]
    payload: dict[str, Any]
    at: datetime

class ScriptedLLM(LLMClient):   # test double: replays a list of Completions
    def __init__(self, script: list[Completion]) -> None: ...
```

Errors: `AgentError` (base), `ModelUnavailableError` (whole chain failed),
`MaxStepsExceededError`, `StructuredOutputError` (validation failed after repair retries),
`ToolError` (handler raised; reported back to the model, not raised to the caller).

## Configuration

```toml
# config/models.toml (defaults, change only after asking; see SPEC.md boundaries)
[roles.reasoning]
chain = ["anthropic/claude-sonnet-5-5", "openai/gpt-5", "ollama/qwen3.5:9b"]

[roles.coding]
chain = ["anthropic/claude-sonnet-5-5", "ollama/qwen3.5:9b"]

[roles.fast]
chain = ["anthropic/claude-haiku-5-5", "ollama/qwen3.5:4b"]

[model_params."ollama_chat/qwen3.5:9b"]  # extra LiteLLM kwargs, per model
think = false                             # Qwen thinking: ~200 s vs ~8 s per answer

[limits]
timeout_s = 120
retries_per_model = 2
structured_repair_retries = 2
```

API keys come from `.env` (loaded at startup); a model whose key is missing is skipped
with a `fallback` event, not an exception.

## Acceptance Criteria

1. **Fallback:** rate limits, connection and 5xx errors are retried `retries_per_model` times;
   overloaded (503) and timed-out models are not retried. After a failure the next model is
   used and the failed one cools down for `cooldown_s` (skipped, unless every model is cooling); a `fallback` event names both
   models and the reason. If all fail → `ModelUnavailableError` listing every attempt.
2. **Tool loop:** a model tool call is validated against the tool's args model, the handler
   runs, and the result is sent back; the loop ends when the model answers without tool calls.
3. **Invalid tool calls** (unknown tool, invalid args, handler exception) are returned to the
   model as an error tool result; the run continues.
4. **Max steps:** exceeding `max_steps` raises `MaxStepsExceededError` with the partial transcript.
5. **Structured output:** `run_structured` returns a validated instance; on validation failure
   it sends the validation error back to the model up to `structured_repair_retries` times,
   then raises `StructuredOutputError`.
6. **Prompts:** `AgentSpec.prompt` resolves to `src/aise/prompts/<prompt>.md`; missing
   variables raise at run start, not mid-run.
7. **Events:** every run emits `start` … `finish` (or `error`) in order, each with `run_id`;
   events are also appended to a JSONL log when a log path is configured.
8. **Accounting:** `AgentResult` includes models used, token counts and duration per step.
9. **No network in tests:** the full default suite passes with `ScriptedLLM` and no keys set.

## Testing Strategy (module-specific)

- `tests/core/test_llm_client.py`: fallback order, skip on missing key, retries
  (LiteLLM monkeypatched).
- `tests/core/test_agent_runner.py`: tool loop, invalid tool call, max steps, event order
  (`ScriptedLLM`).
- `tests/core/test_structured.py`: valid output, repair-then-success, repair exhausted.
- `tests/core/test_prompts.py`: loading, missing file, missing variable.
- `tests/core/test_live.py` (`-m live`): one real round-trip per role with a trivial tool.
- Coverage for `src/aise/core/` ≥ 90 %.

## Boundaries (module-specific, in addition to SPEC.md)

- **Always:** keep `aise.core` free of phase knowledge; no imports from other `aise.*` modules.
- **Ask first:** changing the public interface above (all phase modules depend on it).
- **Never:** log full API keys or entire prompts with secrets; swallow `ModelUnavailableError`.

## Success Criteria

- All acceptance criteria covered by passing tests; `mypy --strict` and `ruff` clean.
- A 20-line example script runs one agent with one tool against a real model and against
  Ollama by changing only `config/models.toml`.

## Open Questions

1. **Model chain defaults:** API keys will be provided by the course; which providers is not
   yet known. `.env.example` lists keys for all LiteLLM providers we may use; the chains in
   `config/models.toml` are adjusted once the keys arrive. Until then, Ollama is the live
   target.

## Decisions

- **MCP (stretch goal, after `testing`):** an `MCPToolset` will turn an MCP server's tools
  into `Tool`s, so `python-adapter`/`deployment` can expose their actions as MCP servers
  without changing this interface. Not part of the current tasks.
