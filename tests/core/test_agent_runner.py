import pytest

from aise.core import (
    AgentEvent,
    AgentRunner,
    AgentSpec,
    Attempt,
    Completion,
    Message,
    ModelRole,
    ScriptedLLM,
)


def text_completion(content: str) -> Completion:
    return Completion(
        message=Message(role="assistant", content=content),
        model="scripted/test",
    )


ECHO_AGENT = AgentSpec(name="echo", prompt="You repeat what you are told.", role=ModelRole.FAST)


async def test_run_returns_final_text_answer() -> None:
    llm = ScriptedLLM([text_completion("hello back")])
    runner = AgentRunner(llm)

    result = await runner.run(ECHO_AGENT, "hello")

    assert result.output == "hello back"


async def test_run_sends_task_as_last_user_message_with_agent_role() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm)

    await runner.run(ECHO_AGENT, "do the thing")

    call = llm.calls[0]
    assert call.role is ModelRole.FAST
    assert call.messages[0].role == "system"
    assert call.messages[-1] == Message(role="user", content="do the thing")


async def test_run_places_history_between_system_prompt_and_task() -> None:
    llm = ScriptedLLM([text_completion("ok")])
    runner = AgentRunner(llm)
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
    runner = AgentRunner(llm)

    result = await runner.run(ECHO_AGENT, "go")

    assert result.messages[-1] == Message(role="assistant", content="done")


async def test_run_emits_events_in_order_with_one_run_id() -> None:
    events: list[AgentEvent] = []
    llm = ScriptedLLM([text_completion("hi")])
    runner = AgentRunner(llm, events=events.append)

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
    runner = AgentRunner(ScriptedLLM([answered_by_fallback]), events=events.append)

    await runner.run(ECHO_AGENT, "hello")

    assert [e.kind for e in events] == ["start", "model_call", "fallback", "message", "finish"]
    assert events[2].payload == {
        "from_model": "anthropic/primary",
        "to_model": "ollama_chat/local",
        "reason": "RateLimitError: slow down",
    }


async def test_each_run_gets_its_own_run_id() -> None:
    llm = ScriptedLLM([text_completion("a"), text_completion("b")])
    runner = AgentRunner(llm)

    first = await runner.run(ECHO_AGENT, "1")
    second = await runner.run(ECHO_AGENT, "2")

    assert first.run_id != second.run_id


async def test_scripted_llm_fails_loudly_when_script_is_exhausted() -> None:
    llm = ScriptedLLM([])
    runner = AgentRunner(llm)

    with pytest.raises(AssertionError, match="exhausted"):
        await runner.run(ECHO_AGENT, "hello")
