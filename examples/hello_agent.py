"""Smallest end-to-end use of agent-core: one agent, one tool, one structured answer.

Run from the project root:  uv run python examples/hello_agent.py
Models come from config/models.toml; the event log goes to logs/hello_agent.jsonl.
"""

import asyncio
from pathlib import Path

from pydantic import BaseModel

from aise.core import AgentEvent, AgentSpec, ModelRole, Tool
from aise.core.events import JsonlEventSink, fan_out
from aise.core.llm import create_runner


class AddArgs(BaseModel):
    a: int
    b: int


class Answer(BaseModel):
    result: int
    explanation: str


async def add(args: AddArgs) -> str:
    return str(args.a + args.b)


def show(event: AgentEvent) -> None:
    print(f"[{event.kind}] {event.payload}")


async def main() -> None:
    runner = create_runner(events=fan_out(show, JsonlEventSink(Path("logs/hello_agent.jsonl"))))
    agent = AgentSpec(
        name="hello",
        prompt="demo/echo",
        role=ModelRole.FAST,
        tools=[Tool(name="add", description="Add two integers", args=AddArgs, handler=add)],
    )
    answer = await runner.run_structured(
        agent, "What is 1234 + 5678? Use the add tool.", output=Answer, project_name="hello"
    )
    print(answer)


if __name__ == "__main__":
    asyncio.run(main())
