"""The orchestrator with a real model (config/models.toml, role reasoning). Run: -m live"""

from pathlib import Path

import pytest

from aise.workflow import Phase, Workflow

from .conftest import DEVELOPER, fake_agents

pytestmark = pytest.mark.live


async def approved_design(tmp_path: Path) -> Workflow:
    workflow = Workflow.create(
        tmp_path / "todo",
        name="Todo",
        description="A small todo app",
        agents=fake_agents(),
        developer=DEVELOPER,
    )
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):
        await workflow.start(phase)
        await workflow.approve(phase)
    return workflow


async def test_a_why_question_goes_to_ask_phase(tmp_path: Path) -> None:
    workflow = await approved_design(tmp_path)

    reply = await workflow.chat("Why does the class diagram contain a Task class?", Phase.DESIGN)

    assert any(action.startswith("ask_phase(design)") for action in reply.actions), reply


async def test_a_change_request_goes_to_change_phase(tmp_path: Path) -> None:
    workflow = await approved_design(tmp_path)

    reply = await workflow.chat("Please rename the class Task to TodoItem in the design.")

    assert any(action.startswith("change_phase(") for action in reply.actions), reply
    assert not any("failed" in action for action in reply.actions), reply
