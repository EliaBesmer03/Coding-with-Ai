from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.core import (
    AgentEvent,
    AgentRunner,
    AgentSpec,
    Attempt,
    Completion,
    Message,
    ModelRole,
    ScriptedLLM,
    Tool,
    ToolCall,
)
from aise.core.errors import MaxStepsExceededError, PromptNotFoundError
from aise.core.prompts import PromptLibrary

TEST_PROMPTS = PromptLibrary(Path(__file__).parent / "prompts")


def text_completion(content: str) -> Completion:
    return Completion(
        message=Message(role="assistant", content=content),
        model="scripted/test",
    )


ECHO_AGENT = AgentSpec(name="echo", prompt="echo", role=ModelRole.FAST)


async def test_run_returns_final_text_answer() -> None:
    llm = ScriptedLLM([text_completion("hello back")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    result = await runner.run(ECHO_AGENT, "hello")

    assert result.output == "hello back"


async def test_run_sends_task_as_last_user_message_with_agent_role() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run(ECHO_AGENT, "do the thing")

    call = llm.calls[0]
    assert call.role is ModelRole.FAST
    assert call.messages[0].role == "system"
    assert call.messages[-1] == Message(role="user", content="do the thing")


async def test_run_places_history_between_system_prompt_and_task() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)
    history = [
        Message(role="user", content="earlier question"),
        Message(role="assistant", content="earlier answer"),
    ]

    await runner.run(ECHO_AGENT, "follow-up", history=history)

    sent = llm.calls[0].messages
    assert sent[1:3] == history
    assert sent[3].content == "follow-up"


async def test_result_transcript_ends_with_assistant_answer() -> None:
    llm = ScriptedLLM([text_completion("done")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    result = await runner.run(ECHO_AGENT, "go")

    assert result.messages[-1] == Message(role="assistant", content="done")


async def test_run_emits_events_in_order_with_one_run_id() -> None:
    events: list[AgentEvent] = []
    llm = ScriptedLLM([text_completion("hi")])
    runner = AgentRunner(llm, events=events.append, prompts=TEST_PROMPTS)

    result = await runner.run(ECHO_AGENT, "hello")

    assert [e.kind for e in events] == ["start", "model_call", "message", "finish"]
    assert {e.run_id for e in events} == {result.run_id}
    assert all(e.agent == "echo" for e in events)


async def test_fallbacks_reported_by_the_client_become_fallback_events() -> None:
    events: list[AgentEvent] = []
    answered_by_fallback = Completion(
        message=Message(role="assistant", content="hi"),
        model="ollama_chat/local",
        failed_attempts=[Attempt(model="anthropic/primary", reason="RateLimitError: slow down")],
    )
    runner = AgentRunner(
        ScriptedLLM([answered_by_fallback]), events=events.append, prompts=TEST_PROMPTS
    )

    await runner.run(ECHO_AGENT, "hello")

    assert [e.kind for e in events] == ["start", "model_call", "fallback", "message", "finish"]
    assert events[2].payload == {
        "from_model": "anthropic/primary",
        "to_model": "ollama_chat/local",
        "reason": "RateLimitError: slow down",
    }


async def test_each_run_gets_its_own_run_id() -> None:
    llm = ScriptedLLM([text_completion("a"), text_completion("b")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    first = await runner.run(ECHO_AGENT, "1")
    second = await runner.run(ECHO_AGENT, "2")

    assert first.run_id != second.run_id


async def test_scripted_llm_fails_loudly_when_script_is_exhausted() -> None:
    llm = ScriptedLLM([])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    with pytest.raises(AssertionError, match="exhausted"):
        await runner.run(ECHO_AGENT, "hello")


class AddArgs(BaseModel):
    a: int
    b: int


def tool_call_completion(*calls: ToolCall) -> Completion:
    return Completion(
        message=Message(role="assistant", tool_calls=list(calls)),
        model="scripted/test",
    )


def calculator_agent(handler_log: list[AddArgs], max_steps: int = 12) -> AgentSpec:
    async def add(args: AddArgs) -> str:
        handler_log.append(args)
        return str(args.a + args.b)

    add_tool = Tool(name="add", description="Add two integers", args=AddArgs, handler=add)
    return AgentSpec(
        name="calculator",
        prompt="calculator",
        role=ModelRole.CODING,
        tools=[add_tool],
        max_steps=max_steps,
    )


async def test_tool_call_is_executed_and_result_sent_back_to_model() -> None:
    received: list[AddArgs] = []
    llm = ScriptedLLM(
        [
            tool_call_completion(ToolCall(id="c1", name="add", arguments='{"a": 2, "b": 3}')),
            text_completion("2 + 3 = 5"),
        ]
    )
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    result = await runner.run(calculator_agent(received), "what is 2 + 3?")

    assert result.output == "2 + 3 = 5"
    assert received == [AddArgs(a=2, b=3)]
    assert llm.calls[1].messages[-1] == Message(role="tool", tool_call_id="c1", content="5")


async def test_agent_tools_are_offered_to_the_model_as_specs() -> None:
    llm = ScriptedLLM([text_completion("no tool needed")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run(calculator_agent([]), "hi")

    offered = llm.calls[0].tools
    assert offered is not None
    assert [spec.name for spec in offered] == ["add"]


async def test_agent_without_tools_offers_none() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run(ECHO_AGENT, "hi")

    assert llm.calls[0].tools is None


async def test_failing_tool_call_is_returned_to_model_and_run_continues() -> None:
    llm = ScriptedLLM(
        [
            tool_call_completion(ToolCall(id="c1", name="multiply", arguments="{}")),
            text_completion("sorry, I can only add"),
        ]
    )
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    result = await runner.run(calculator_agent([]), "what is 2 * 3?")

    assert result.output == "sorry, I can only add"
    tool_reply = llm.calls[1].messages[-1]
    assert tool_reply.role == "tool"
    assert tool_reply.content is not None
    assert "unknown tool 'multiply'" in tool_reply.content


async def test_several_tool_calls_in_one_step_are_all_answered_in_order() -> None:
    received: list[AddArgs] = []
    llm = ScriptedLLM(
        [
            tool_call_completion(
                ToolCall(id="c1", name="add", arguments='{"a": 1, "b": 1}'),
                ToolCall(id="c2", name="add", arguments='{"a": 2, "b": 2}'),
            ),
            text_completion("2 and 4"),
        ]
    )
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run(calculator_agent(received), "two sums")

    tool_replies = [m for m in llm.calls[1].messages if m.role == "tool"]
    assert [(m.tool_call_id, m.content) for m in tool_replies] == [("c1", "2"), ("c2", "4")]


async def test_tool_steps_emit_tool_call_and_tool_result_events() -> None:
    events: list[AgentEvent] = []
    llm = ScriptedLLM(
        [
            tool_call_completion(ToolCall(id="c1", name="add", arguments='{"a": 2, "b": 3}')),
            text_completion("5"),
        ]
    )
    runner = AgentRunner(llm, events=events.append, prompts=TEST_PROMPTS)

    await runner.run(calculator_agent([]), "2 + 3")

    assert [e.kind for e in events] == [
        "start",
        "model_call",
        "tool_call",
        "tool_result",
        "model_call",
        "message",
        "finish",
    ]
    assert events[3].payload == {"id": "c1", "name": "add", "ok": True, "content": "5"}


async def test_model_that_never_stops_calling_tools_hits_max_steps() -> None:
    endless = [
        tool_call_completion(ToolCall(id=f"c{i}", name="add", arguments='{"a": 1, "b": 1}'))
        for i in range(3)
    ]
    runner = AgentRunner(ScriptedLLM(endless), prompts=TEST_PROMPTS)

    with pytest.raises(MaxStepsExceededError) as raised:
        await runner.run(calculator_agent([], max_steps=3), "loop forever")

    assert raised.value.max_steps == 3
    assert sum(1 for m in raised.value.transcript if m.role == "tool") == 3


async def test_system_message_is_the_rendered_prompt_file() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run(ECHO_AGENT, "hello")

    assert llm.calls[0].messages[0] == Message(
        role="system", content="You repeat what you are told.\n"
    )


async def test_missing_prompt_file_fails_before_any_model_call() -> None:
    llm = ScriptedLLM([text_completion("never sent")])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)
    agent = AgentSpec(name="ghost", prompt="does/not/exist", role=ModelRole.FAST)

    with pytest.raises(PromptNotFoundError):
        await runner.run(agent, "hello")

    assert llm.calls == []
