from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.core import (
    AgentEvent,
    AgentRunner,
    AgentSpec,
    Completion,
    Message,
    ModelRole,
    ScriptedLLM,
    Tool,
    ToolCall,
    ToolSpec,
    Usage,
)
from aise.core.errors import ModelUnavailableError, StructuredOutputError
from aise.core.events import JsonlEventSink, fan_out
from aise.core.prompts import PromptLibrary
from aise.core.types import Attempt

TEST_PROMPTS = PromptLibrary(Path(__file__).parent / "prompts")
ECHO_AGENT = AgentSpec(name="echo", prompt="echo", role=ModelRole.FAST)


class AddArgs(BaseModel):
    a: int
    b: int


async def add(args: AddArgs) -> str:
    return str(args.a + args.b)


CALCULATOR = AgentSpec(
    name="calculator",
    prompt="calculator",
    role=ModelRole.CODING,
    tools=[Tool(name="add", description="Add", args=AddArgs, handler=add)],
)


class UnavailableLLM:
    """Every model in the chain failed; the reason quotes whatever the provider said."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion:
        raise ModelUnavailableError(role, [Attempt(model="anthropic/x", reason=self._reason)])


def tool_step(prompt_tokens: int, completion_tokens: int) -> Completion:
    return Completion(
        message=Message(
            role="assistant",
            tool_calls=[ToolCall(id="c1", name="add", arguments='{"a": 2, "b": 3}')],
        ),
        model="ollama_chat/local",
        usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


def final_step(content: str, prompt_tokens: int, completion_tokens: int) -> Completion:
    return Completion(
        message=Message(role="assistant", content=content),
        model="anthropic/primary",
        usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


async def test_jsonl_log_holds_every_event_of_a_tool_run_in_order(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "agents.jsonl"
    seen: list[AgentEvent] = []
    llm = ScriptedLLM([tool_step(10, 5), final_step("5", 20, 7)])
    runner = AgentRunner(
        llm, events=fan_out(seen.append, JsonlEventSink(log)), prompts=TEST_PROMPTS
    )

    await runner.run(CALCULATOR, "2 + 3")

    logged = [AgentEvent.model_validate_json(line) for line in log.read_text().splitlines()]
    assert logged == seen
    assert [e.kind for e in logged] == [
        "start",
        "model_call",
        "tool_call",
        "tool_result",
        "model_call",
        "message",
        "finish",
    ]


async def test_jsonl_log_appends_across_runs(tmp_path: Path) -> None:
    log = tmp_path / "agents.jsonl"
    llm = ScriptedLLM([final_step("a", 1, 1), final_step("b", 1, 1)])
    runner = AgentRunner(llm, events=JsonlEventSink(log), prompts=TEST_PROMPTS)

    first = await runner.run(ECHO_AGENT, "1")
    second = await runner.run(ECHO_AGENT, "2")

    run_ids = {AgentEvent.model_validate_json(line).run_id for line in log.read_text().splitlines()}
    assert run_ids == {first.run_id, second.run_id}


async def test_result_lists_model_tokens_and_duration_per_model_call() -> None:
    llm = ScriptedLLM([tool_step(10, 5), final_step("5", 20, 7)])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    result = await runner.run(CALCULATOR, "2 + 3")

    assert [(s.model, s.prompt_tokens, s.completion_tokens) for s in result.steps] == [
        ("ollama_chat/local", 10, 5),
        ("anthropic/primary", 20, 7),
    ]
    assert all(step.duration_s >= 0 for step in result.steps)
    assert (result.prompt_tokens, result.completion_tokens) == (30, 12)


async def test_finish_event_carries_token_totals() -> None:
    events: list[AgentEvent] = []
    llm = ScriptedLLM([tool_step(10, 5), final_step("5", 20, 7)])
    runner = AgentRunner(llm, events=events.append, prompts=TEST_PROMPTS)

    await runner.run(CALCULATOR, "2 + 3")

    finish = events[-1]
    assert finish.payload["prompt_tokens"] == 30
    assert finish.payload["completion_tokens"] == 12


async def test_failing_run_emits_error_event_then_raises() -> None:
    events: list[AgentEvent] = []
    runner = AgentRunner(UnavailableLLM("rate limited"), events=events.append, prompts=TEST_PROMPTS)

    with pytest.raises(ModelUnavailableError):
        await runner.run(ECHO_AGENT, "hello")

    assert [e.kind for e in events] == ["start", "model_call", "error"]
    assert events[-1].payload["error"] == "ModelUnavailableError"
    assert "rate limited" in events[-1].payload["message"]


async def test_failed_structured_run_emits_error_event() -> None:
    class Answer(BaseModel):
        value: int

    events: list[AgentEvent] = []
    llm = ScriptedLLM([final_step("not json", 1, 1)])
    runner = AgentRunner(llm, events=events.append, prompts=TEST_PROMPTS, repair_retries=0)

    with pytest.raises(StructuredOutputError):
        await runner.run_structured(ECHO_AGENT, "give a number", output=Answer)

    assert events[-1].kind == "error"
    assert events[-1].payload["error"] == "StructuredOutputError"


async def test_api_keys_from_the_environment_never_reach_events_or_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-ant-test-0123456789abcdef"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    log = tmp_path / "agents.jsonl"
    seen: list[AgentEvent] = []
    leaky = UnavailableLLM(f"AuthenticationError: invalid x-api-key {secret}")
    runner = AgentRunner(
        leaky, events=fan_out(seen.append, JsonlEventSink(log)), prompts=TEST_PROMPTS
    )

    with pytest.raises(ModelUnavailableError):
        await runner.run(ECHO_AGENT, f"my key is {secret}")

    assert secret not in log.read_text()
    assert all(secret not in e.model_dump_json() for e in seen)
    assert "***" in log.read_text()
