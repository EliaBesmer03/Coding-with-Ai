"""Smoke tests against the real models in config/models.toml.

Not part of the default run (they cost time and money). Run with:  uv run pytest -m live
Uses the first model per role that has a key; without keys that is the local Ollama model.
"""

from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.core import AgentEvent, AgentSpec, ModelRole, Tool
from aise.core.llm import create_runner
from aise.core.prompts import PromptLibrary

pytestmark = pytest.mark.live

TEST_PROMPTS = PromptLibrary(Path(__file__).parent / "prompts")


class AddArgs(BaseModel):
    a: int
    b: int


async def add(args: AddArgs) -> str:
    return str(args.a + args.b)


class Sum(BaseModel):
    result: int


@pytest.mark.parametrize("role", list(ModelRole))
async def test_round_trip_with_one_tool_call(role: ModelRole) -> None:
    events: list[AgentEvent] = []
    runner = create_runner(events=events.append, prompts=TEST_PROMPTS)
    agent = AgentSpec(
        name=f"live-{role}",
        prompt="calculator",
        role=role,
        tools=[Tool(name="add", description="Add two integers", args=AddArgs, handler=add)],
    )

    result = await runner.run(agent, "Use the add tool to compute 1234 + 5678. Reply with the sum.")

    tool_results = [e for e in events if e.kind == "tool_result"]
    assert tool_results, f"{result.steps[-1].model} answered without calling the tool"
    assert tool_results[0].payload["ok"]
    assert "6912" in result.output.replace(",", "").replace("'", "")


async def test_structured_answer() -> None:
    runner = create_runner(prompts=TEST_PROMPTS)
    agent = AgentSpec(name="live-structured", prompt="echo", role=ModelRole.FAST)

    answer = await runner.run_structured(agent, "What is 40 + 2?", output=Sum)

    assert answer.result == 42
