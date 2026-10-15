import json
from pathlib import Path

from aise.core import AgentEvent, Completion, Message, ScriptedLLM
from aise.store import ArtifactKind
from aise.workflow import Phase, Workflow, WorkflowEvent

from .conftest import DEVELOPER, FakeAgent


def says(text: str) -> Completion:
    return Completion(message=Message(role="assistant", content=text), model="scripted/test")


def default_workflow(tmp_path: Path, agents: dict[Phase, FakeAgent], llm: ScriptedLLM) -> Workflow:
    return Workflow.create(
        tmp_path / "todo",
        name="Todo",
        description="todo",
        agents=agents,
        llm=llm,  # everything else is the default wiring
        developer=DEVELOPER,
    )


async def test_agent_events_reach_subscribers_and_the_log(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = default_workflow(tmp_path, agents, ScriptedLLM([says("Hello!")]))
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    await workflow.chat("Hi")

    agent_events = [e for e in events if e.kind == "agent"]
    assert [e.payload["kind"] for e in agent_events] == [
        "start",
        "model_call",
        "message",
        "finish",
    ]
    assert agent_events[0].payload["agent"] == "orchestrator"
    log = workflow.workspace.root / ".aise/logs/agents.jsonl"
    logged = [AgentEvent.model_validate_json(line) for line in log.read_text().splitlines()]
    assert [e.kind for e in logged] == ["start", "model_call", "message", "finish"]


async def test_event_log_is_not_committed(tmp_path: Path, agents: dict[Phase, FakeAgent]) -> None:
    workflow = default_workflow(tmp_path, agents, ScriptedLLM([says("Hello!")]))

    await workflow.chat("Hi")

    assert workflow.workspace.uncommitted_changes() == []


async def test_default_wiring_traces_python_code_elements(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = default_workflow(tmp_path, agents, ScriptedLLM([]))
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        await workflow.start(phase)
        await workflow.approve(phase)

    refs = workflow.workspace.trace_index().where("class:Task")

    assert [(r.kind, r.path, r.element) for r in refs] == [
        (ArtifactKind.CODE, "src/todo/task.py", "Task")
    ]


async def test_reopened_workflow_keeps_the_default_wiring(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    created = default_workflow(tmp_path, agents, ScriptedLLM([]))

    reopened = Workflow.open(
        created.workspace.root, agents=agents, llm=ScriptedLLM([says("Back again.")])
    )
    events: list[WorkflowEvent] = []
    reopened.subscribe(events.append)
    reply = await reopened.chat("Hello again")

    assert reply.text == "Back again."
    assert any(e.kind == "agent" for e in events)
    assert json.loads((created.workspace.root / ".aise/workflow.json").read_text())["version"] == 1
