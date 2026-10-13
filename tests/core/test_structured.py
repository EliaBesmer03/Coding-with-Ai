from pathlib import Path
from typing import Literal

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
)
from aise.core.errors import StructuredOutputError
from aise.core.prompts import PromptLibrary

TEST_PROMPTS = PromptLibrary(Path(__file__).parent / "prompts")
EXTRACTOR = AgentSpec(name="extractor", prompt="echo", role=ModelRole.REASONING)


class Requirement(BaseModel):
    id: str
    text: str
    priority: Literal["must", "should", "could"]


def answer(content: str) -> Completion:
    return Completion(message=Message(role="assistant", content=content), model="scripted/test")


VALID = '{"id": "REQ-1", "text": "Users can add a task", "priority": "must"}'
WRONG_PRIORITY = '{"id": "REQ-1", "text": "Users can add a task", "priority": "urgent"}'


async def test_valid_json_on_first_try_returns_typed_instance() -> None:
    runner = AgentRunner(ScriptedLLM([answer(VALID)]), prompts=TEST_PROMPTS)

    requirement = await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    assert requirement == Requirement(id="REQ-1", text="Users can add a task", priority="must")


async def test_task_message_tells_the_model_the_json_schema() -> None:
    llm = ScriptedLLM([answer(VALID)])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    task_message = llm.calls[0].messages[-1].content
    assert task_message is not None
    assert task_message.startswith("extract it")
    assert '"priority"' in task_message
    assert "JSON" in task_message


async def test_json_wrapped_in_a_markdown_fence_is_accepted() -> None:
    fenced = f"Here you go:\n```json\n{VALID}\n```"
    runner = AgentRunner(ScriptedLLM([answer(fenced)]), prompts=TEST_PROMPTS)

    requirement = await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    assert requirement.id == "REQ-1"


async def test_invalid_then_valid_is_repaired_with_the_validation_error() -> None:
    llm = ScriptedLLM([answer(WRONG_PRIORITY), answer(VALID)])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    requirement = await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    assert requirement.priority == "must"
    repair_request = llm.calls[1].messages[-1]
    assert repair_request.role == "user"
    assert repair_request.content is not None
    assert "priority" in repair_request.content
    assert llm.calls[1].messages[-2].content == WRONG_PRIORITY


async def test_prose_instead_of_json_is_repaired() -> None:
    llm = ScriptedLLM([answer("The requirement is that users can add tasks."), answer(VALID)])
    runner = AgentRunner(llm, prompts=TEST_PROMPTS)

    requirement = await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    assert requirement.id == "REQ-1"
    assert len(llm.calls) == 2


async def test_gives_up_after_one_try_plus_repair_retries() -> None:
    llm = ScriptedLLM([answer(WRONG_PRIORITY)] * 3)
    runner = AgentRunner(llm, prompts=TEST_PROMPTS, repair_retries=2)

    with pytest.raises(StructuredOutputError) as raised:
        await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    assert len(llm.calls) == 3
    assert raised.value.raw_output == WRONG_PRIORITY
    assert "priority" in raised.value.errors


async def test_repairs_stay_within_one_run() -> None:
    events: list[AgentEvent] = []
    llm = ScriptedLLM([answer(WRONG_PRIORITY), answer(VALID)])
    runner = AgentRunner(llm, events=events.append, prompts=TEST_PROMPTS)

    await runner.run_structured(EXTRACTOR, "extract it", output=Requirement)

    kinds = [e.kind for e in events]
    assert kinds.count("start") == 1
    assert kinds.count("finish") == 1
    assert kinds[-1] == "finish"
    assert len({e.run_id for e in events}) == 1


async def test_history_and_prompt_vars_are_passed_through(tmp_path: Path) -> None:
    (tmp_path / "scoped.md").write_text("Project: ${project_name}")
    llm = ScriptedLLM([answer(VALID)])
    runner = AgentRunner(llm, prompts=PromptLibrary(tmp_path))
    agent = AgentSpec(name="scoped", prompt="scoped", role=ModelRole.REASONING)
    history = [Message(role="user", content="earlier"), Message(role="assistant", content="ok")]

    await runner.run_structured(
        agent, "extract it", output=Requirement, history=history, project_name="todo-app"
    )

    sent = llm.calls[0].messages
    assert sent[0].content == "Project: todo-app"
    assert sent[1:3] == history
