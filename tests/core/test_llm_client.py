import asyncio
import os
from pathlib import Path
from typing import Any

import litellm
import pytest
from litellm.exceptions import (
    AuthenticationError,
    RateLimitError,
    ServiceUnavailableError,
    Timeout,
)

from aise.core import AgentSpec, Message, ModelRole, ToolCall, ToolSpec
from aise.core.config import Limits, ModelsConfig, RoleConfig
from aise.core.errors import ModelUnavailableError, StructuredOutputError
from aise.core.llm import LiteLLMClient, create_runner
from aise.core.prompts import PromptLibrary


def config_with_chain(*models: str, retries: int = 2, cooldown: float = 0) -> ModelsConfig:
    chain = RoleConfig(chain=list(models))
    return ModelsConfig(
        roles={role: chain for role in ModelRole},
        limits=Limits(timeout_s=7, retries_per_model=retries, cooldown_s=cooldown),
    )


def text_response(model: str, content: str) -> litellm.ModelResponse:
    return litellm.ModelResponse(
        model=model,
        choices=[{"index": 0, "message": {"role": "assistant", "content": content}}],
        usage={"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16},
    )


def rate_limited(model: str) -> RateLimitError:
    return RateLimitError("slow down", llm_provider="test", model=model)


class FakeCompletion:
    """Stands in for litellm.acompletion: per-model queue of responses or exceptions."""

    def __init__(self, outcomes: dict[str, list[Any]]) -> None:
        self._outcomes = outcomes
        self.calls: list[dict[str, Any]] = []

    def calls_to(self, model: str) -> int:
        return sum(1 for c in self.calls if c["model"] == model)

    async def __call__(self, **kwargs: Any) -> litellm.ModelResponse:
        self.calls.append(kwargs)
        outcome = self._outcomes[kwargs["model"]].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, litellm.ModelResponse)
        return outcome


@pytest.fixture(autouse=True)
def provider_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")


HELLO = [Message(role="user", content="hi")]


async def test_primary_model_answers() -> None:
    fake = FakeCompletion({"anthropic/primary": [text_response("anthropic/primary", "hello")]})
    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=fake)

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.message == Message(role="assistant", content="hello")
    assert completion.model == "anthropic/primary"
    assert (completion.usage.prompt_tokens, completion.usage.completion_tokens) == (11, 5)
    assert completion.failed_attempts == []


async def test_transient_error_is_retried_on_the_same_model() -> None:
    fake = FakeCompletion(
        {
            "anthropic/primary": [
                rate_limited("anthropic/primary"),
                text_response("anthropic/primary", "ok"),
            ]
        }
    )
    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=fake, backoff_s=0)

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "anthropic/primary"
    assert fake.calls_to("anthropic/primary") == 2


async def test_a_hanging_model_is_not_retried_but_left_for_the_next_one() -> None:
    timed_out = Timeout("took too long", model="ollama_chat/local", llm_provider="ollama")
    fake = FakeCompletion(
        {
            "ollama_chat/local": [timed_out],
            "anthropic/primary": [text_response("anthropic/primary", "ok")],
        }
    )
    client = LiteLLMClient(
        config_with_chain("ollama_chat/local", "anthropic/primary"), completion_fn=fake, backoff_s=0
    )

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "anthropic/primary"
    assert fake.calls_to("ollama_chat/local") == 1


async def test_a_provider_call_that_ignores_the_timeout_is_cut_off() -> None:
    async def hanging(**kwargs: Any) -> litellm.ModelResponse:
        await asyncio.sleep(60)
        return text_response(kwargs["model"], "late")

    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=hanging)

    with pytest.raises(ModelUnavailableError) as raised:
        await client.complete(ModelRole.REASONING, HELLO)

    assert "Timeout" in raised.value.attempts[0].reason


async def test_falls_back_after_retries_are_used_up() -> None:
    fake = FakeCompletion(
        {
            "anthropic/primary": [rate_limited("anthropic/primary")] * 3,
            "openai/secondary": [text_response("openai/secondary", "from fallback")],
        }
    )
    client = LiteLLMClient(
        config_with_chain("anthropic/primary", "openai/secondary", retries=2),
        completion_fn=fake,
        backoff_s=0,
    )

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "openai/secondary"
    assert fake.calls_to("anthropic/primary") == 3
    [failed] = completion.failed_attempts
    assert failed.model == "anthropic/primary"
    assert "RateLimitError" in failed.reason


async def test_authentication_error_falls_back_without_retrying() -> None:
    auth_error = AuthenticationError("bad key", llm_provider="anthropic", model="p")
    fake = FakeCompletion(
        {
            "anthropic/primary": [auth_error],
            "openai/secondary": [text_response("openai/secondary", "ok")],
        }
    )
    client = LiteLLMClient(
        config_with_chain("anthropic/primary", "openai/secondary"), completion_fn=fake, backoff_s=0
    )

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "openai/secondary"
    assert fake.calls_to("anthropic/primary") == 1
    assert "AuthenticationError" in completion.failed_attempts[0].reason


async def test_model_without_key_is_skipped_without_calling_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    fake = FakeCompletion({"ollama_chat/local": [text_response("ollama_chat/local", "local")]})
    client = LiteLLMClient(
        config_with_chain("anthropic/primary", "ollama_chat/local"), completion_fn=fake
    )

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "ollama_chat/local"
    assert fake.calls_to("anthropic/primary") == 0
    assert completion.failed_attempts[0].reason == "missing API key"


async def test_all_models_failing_raises_with_every_attempt_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    fake = FakeCompletion({"anthropic/primary": [rate_limited("anthropic/primary")]})
    client = LiteLLMClient(
        config_with_chain("anthropic/primary", "openai/secondary", retries=0),
        completion_fn=fake,
        backoff_s=0,
    )

    with pytest.raises(ModelUnavailableError) as raised:
        await client.complete(ModelRole.REASONING, HELLO)

    assert [a.model for a in raised.value.attempts] == ["anthropic/primary", "openai/secondary"]
    assert "anthropic/primary" in str(raised.value)
    assert "openai/secondary" in str(raised.value)


async def test_tool_calls_in_response_become_tool_calls() -> None:
    response = litellm.ModelResponse(
        model="anthropic/primary",
        choices=[
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "add", "arguments": '{"a": 2, "b": 3}'},
                        }
                    ],
                },
            }
        ],
    )
    fake = FakeCompletion({"anthropic/primary": [response]})
    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=fake)

    completion = await client.complete(ModelRole.CODING, HELLO)

    assert completion.message.tool_calls == [
        ToolCall(id="call_1", name="add", arguments='{"a": 2, "b": 3}')
    ]


async def test_messages_and_tools_are_sent_in_litellm_format() -> None:
    fake = FakeCompletion({"anthropic/primary": [text_response("anthropic/primary", "5")]})
    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=fake)
    conversation = [
        Message(role="user", content="add 2 and 3"),
        Message(
            role="assistant",
            tool_calls=[ToolCall(id="call_1", name="add", arguments='{"a": 2, "b": 3}')],
        ),
        Message(role="tool", tool_call_id="call_1", content="5"),
    ]
    add = ToolSpec(name="add", description="Add two numbers", parameters={"type": "object"})

    await client.complete(ModelRole.CODING, conversation, tools=[add])

    sent = fake.calls[0]
    assert sent["messages"] == [
        {"role": "user", "content": "add 2 and 3"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "add", "arguments": '{"a": 2, "b": 3}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "5"},
    ]
    assert sent["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "add",
                "description": "Add two numbers",
                "parameters": {"type": "object"},
            },
        }
    ]
    assert sent["timeout"] == 7


async def test_no_tools_argument_is_sent_when_agent_has_no_tools() -> None:
    fake = FakeCompletion({"anthropic/primary": [text_response("anthropic/primary", "ok")]})
    client = LiteLLMClient(config_with_chain("anthropic/primary"), completion_fn=fake)

    await client.complete(ModelRole.FAST, HELLO)

    assert "tools" not in fake.calls[0]


async def test_model_params_are_sent_only_to_their_model() -> None:
    fake = FakeCompletion(
        {
            "anthropic/primary": [rate_limited("anthropic/primary")],
            "ollama_chat/local": [text_response("ollama_chat/local", "ok")],
        }
    )
    config = config_with_chain("anthropic/primary", "ollama_chat/local", retries=0)
    config.model_params = {"ollama_chat/local": {"think": False}}
    client = LiteLLMClient(config, completion_fn=fake, backoff_s=0)

    await client.complete(ModelRole.FAST, HELLO)

    primary_call, local_call = fake.calls
    assert "think" not in primary_call
    assert local_call["think"] is False


async def test_model_params_cannot_override_core_arguments() -> None:
    fake = FakeCompletion({"ollama_chat/local": [text_response("ollama_chat/local", "ok")]})
    config = config_with_chain("ollama_chat/local")
    config.model_params = {"ollama_chat/local": {"model": "other/model", "timeout": 1}}
    client = LiteLLMClient(config, completion_fn=fake)

    await client.complete(ModelRole.FAST, HELLO)

    assert fake.calls[0]["model"] == "ollama_chat/local"
    assert fake.calls[0]["timeout"] == 7


async def test_create_runner_applies_limits_from_the_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "models.toml"
    config_file.write_text(
        """
        [roles.reasoning]
        chain = ["anthropic/primary"]
        [roles.coding]
        chain = ["anthropic/primary"]
        [roles.fast]
        chain = ["anthropic/primary"]
        [limits]
        structured_repair_retries = 0
        """
    )
    fake = FakeCompletion({"anthropic/primary": [text_response("anthropic/primary", "not json")]})
    monkeypatch.setattr(litellm, "acompletion", fake)
    runner = create_runner(config_file, prompts=PromptLibrary(Path(__file__).parent / "prompts"))
    agent = AgentSpec(name="echo", prompt="echo", role=ModelRole.FAST)

    with pytest.raises(StructuredOutputError):
        await runner.run_structured(agent, "give a number", output=ToolSpec)

    assert len(fake.calls) == 1


def test_create_runner_reads_dotenv_from_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "somewhere"
    project.mkdir()
    (project / ".env").write_text("AISE_TEST_DOTENV_KEY=from-dotenv\n")
    config_file = Path(__file__).parents[2] / "config" / "models.toml"
    monkeypatch.chdir(project)
    monkeypatch.delenv("AISE_TEST_DOTENV_KEY", raising=False)

    create_runner(config_file)

    assert os.environ.get("AISE_TEST_DOTENV_KEY") == "from-dotenv"
    monkeypatch.delenv("AISE_TEST_DOTENV_KEY")


def overloaded(model: str) -> ServiceUnavailableError:
    return ServiceUnavailableError("high demand", llm_provider="gemini", model=model)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_an_overloaded_model_is_not_retried_but_skipped_at_once() -> None:
    fake = FakeCompletion(
        {
            "gemini/busy": [overloaded("gemini/busy")],
            "gemini/steady": [text_response("gemini/steady", "ok")],
        }
    )
    client = LiteLLMClient(
        config_with_chain("gemini/busy", "gemini/steady", retries=2),
        completion_fn=fake,
        backoff_s=0,
    )

    completion = await client.complete(ModelRole.REASONING, HELLO)

    assert completion.model == "gemini/steady"
    assert fake.calls_to("gemini/busy") == 1


async def test_a_failed_model_cools_down_and_is_tried_again_later(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    clock = FakeClock()
    fake = FakeCompletion(
        {
            "gemini/busy": [overloaded("gemini/busy"), text_response("gemini/busy", "back")],
            "gemini/steady": [
                text_response("gemini/steady", "1"),
                text_response("gemini/steady", "2"),
            ],
        }
    )
    client = LiteLLMClient(
        config_with_chain("gemini/busy", "gemini/steady", cooldown=300),
        completion_fn=fake,
        backoff_s=0,
        clock=clock,
    )

    await client.complete(ModelRole.REASONING, HELLO)
    second = await client.complete(ModelRole.REASONING, HELLO)
    clock.now += 301
    third = await client.complete(ModelRole.REASONING, HELLO)

    assert fake.calls_to("gemini/busy") == 2  # skipped during the cooldown, tried after it
    assert second.model == "gemini/steady"
    assert "cooling down" in second.failed_attempts[0].reason
    assert third.model == "gemini/busy"


async def test_when_every_model_is_cooling_down_they_still_get_one_more_try() -> None:
    clock = FakeClock()
    fake = FakeCompletion(
        {"gemini/only": [overloaded("gemini/only"), text_response("gemini/only", "recovered")]}
    )
    client = LiteLLMClient(
        config_with_chain("gemini/only", cooldown=300), completion_fn=fake, backoff_s=0, clock=clock
    )

    with pytest.raises(ModelUnavailableError):
        await client.complete(ModelRole.FAST, HELLO)
    completion = await client.complete(ModelRole.FAST, HELLO)

    assert completion.message.content == "recovered"
