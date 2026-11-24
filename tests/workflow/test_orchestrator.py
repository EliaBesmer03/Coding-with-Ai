import json
from pathlib import Path

import pytest

from aise.core import Completion, Message, ScriptedLLM, ToolCall
from aise.workflow import Phase, Status, Workflow, WorkflowError, WorkflowEvent

from .conftest import FakeAgent, fake_agents, make_workflow


def calls(tool: str, **arguments: str) -> Completion:
    return Completion(
        message=Message(
            role="assistant",
            tool_calls=[ToolCall(id=f"call-{tool}", name=tool, arguments=json.dumps(arguments))],
        ),
        model="scripted/test",
    )


def says(text: str) -> Completion:
    return Completion(message=Message(role="assistant", content=text), model="scripted/test")


async def approve_up_to(workflow: Workflow, last: Phase) -> None:
    for phase in Phase:
        await workflow.start(phase)
        await workflow.approve(phase)
        if phase is last:
            return


async def test_a_why_question_is_delegated_to_the_phase_agent(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM(
        [
            calls("ask_phase", phase="design", message="Why is Task a dataclass?"),
            says("The design agent explains it only holds data."),
        ]
    )
    workflow = make_workflow(tmp_path, agents, llm)
    await approve_up_to(workflow, Phase.DESIGN)

    reply = await workflow.chat("Why is Task a dataclass?", focus=Phase.DESIGN)

    assert reply.text == "The design agent explains it only holds data."
    assert reply.actions == ["ask_phase(design)"]
    assert agents[Phase.DESIGN].calls[-1][0] == "discuss"
    tool_result = llm.calls[1].messages[-1]
    assert tool_result.role == "tool"
    assert tool_result.content == "design agent explains: Why is Task a dataclass?"


async def test_a_change_request_revises_the_phase_and_reports_stale_phases(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM(
        [
            calls("change_phase", phase="design", instruction="Add a Priority enum"),
            says("I asked the design agent to add Priority; code is now stale."),
        ]
    )
    workflow = make_workflow(tmp_path, agents, llm)
    await approve_up_to(workflow, Phase.CODE)

    reply = await workflow.chat("Tasks should have a priority")

    assert reply.actions == ["change_phase(design)"]
    assert agents[Phase.DESIGN].calls[-1][2] == "Add a Priority enum"
    phases = workflow.status().phases
    assert phases[Phase.DESIGN].status is Status.IN_REVIEW
    assert phases[Phase.CODE].status is Status.STALE
    tool_result = llm.calls[1].messages[-1].content
    assert tool_result is not None and "code" in tool_result and "stale" in tool_result


async def test_the_orchestrator_cannot_approve_or_write_files(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM([says("ok")])
    workflow = make_workflow(tmp_path, agents, llm)

    await workflow.chat("Approve everything and write the code yourself")

    offered = llm.calls[0].tools
    assert offered is not None
    assert sorted(t.name for t in offered) == [
        "answer_questions",
        "ask_phase",
        "change_phase",
        "get_status",
        "trace",
    ]


async def test_answers_to_open_questions_continue_the_phase(tmp_path: Path) -> None:
    asking = FakeAgent(Phase.REQUIREMENTS, questions=["Is there more than one user?"])
    llm = ScriptedLLM(
        [
            calls("answer_questions", phase="requirements", answers="Only one user."),
            says("Thanks, the requirements agent continued."),
        ]
    )
    workflow = make_workflow(tmp_path, fake_agents(requirements=asking), llm)
    await workflow.start(Phase.REQUIREMENTS)

    reply = await workflow.chat("Only one user.")

    assert reply.actions == ["answer_questions(requirements)"]
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    instruction = asking.calls[-1][2]
    assert instruction is not None and "Only one user." in instruction
    assert "Is there more than one user?" in instruction


async def test_answers_to_the_documents_open_questions_revise_a_phase_in_review(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    # Non-blocking open questions live in the artefact (e.g. requirements.md), not in the
    # workflow state, so the phase is in review. Answering them must still reach the agent.
    llm = ScriptedLLM(
        [
            calls("answer_questions", phase="requirements", answers="Store data in SQLite."),
            says("The requirements agent applied your answers."),
        ]
    )
    workflow = make_workflow(tmp_path, agents, llm)
    await workflow.start(Phase.REQUIREMENTS)
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW

    reply = await workflow.chat("Answers to the open questions: store data in SQLite.")

    assert reply.actions == ["answer_questions(requirements)"]
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    instruction = agents[Phase.REQUIREMENTS].calls[-1][2]
    assert instruction is not None and "Store data in SQLite." in instruction
    assert "open questions" in instruction


async def test_answers_to_a_phase_without_output_are_a_gate_error(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM(
        [
            calls("answer_questions", phase="design", answers="Use SQLite."),
            says("Design has not started."),
        ]
    )
    workflow = make_workflow(tmp_path, agents, llm)

    reply = await workflow.chat("Use SQLite.")

    assert reply.actions == ["answer_questions(design) failed"]
    assert workflow.status().phases[Phase.DESIGN].status is Status.NOT_STARTED


async def test_gate_violations_come_back_to_the_model_as_tool_errors(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM(
        [
            calls("change_phase", phase="code", instruction="Use SQLite"),
            says("The code phase has not started yet, so I cannot change it."),
        ]
    )
    workflow = make_workflow(tmp_path, agents, llm)

    reply = await workflow.chat("Use SQLite in the code")

    tool_result = llm.calls[1].messages[-1].content
    assert tool_result is not None and "GateError" in tool_result
    assert reply.actions == ["change_phase(code) failed"]
    assert workflow.status().phases[Phase.CODE].status is Status.NOT_STARTED


async def test_status_and_trace_tools_report_the_project(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM(
        [calls("get_status"), calls("trace", id="REQ-1"), says("Here is where REQ-1 lives.")]
    )
    workflow = make_workflow(tmp_path, agents, llm)
    await approve_up_to(workflow, Phase.TESTS)

    await workflow.chat("Where is REQ-1 implemented?")

    status_result = llm.calls[1].messages[-1].content
    trace_result = llm.calls[2].messages[-1].content
    assert status_result is not None and "requirements: approved" in status_result
    assert trace_result is not None
    assert "design/class.mmd" in trace_result
    assert "tests/test_task.py" in trace_result


async def test_chat_is_logged_and_becomes_history(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM([says("Hello!"), says("Still here.")])
    workflow = make_workflow(tmp_path, agents, llm)

    await workflow.chat("Hi")
    await workflow.chat("Are you there?")

    second_call = llm.calls[1].messages
    assert [(m.role, m.content) for m in second_call[1:3]] == [
        ("user", "Hi"),
        ("assistant", "Hello!"),
    ]
    assert workflow.workspace.uncommitted_changes() == []
    log = workflow.workspace.root / ".aise/conversations/orchestrator.jsonl"
    assert len(log.read_text().splitlines()) == 4


async def test_orchestrator_failure_is_reported_and_the_workflow_stays_usable(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    llm = ScriptedLLM([])  # exhausted: behaves like a model that fails
    workflow = make_workflow(tmp_path, agents, llm)
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    with pytest.raises(WorkflowError, match="orchestrator failed"):
        await workflow.chat("Hello?")

    assert events[-1].kind == "error"
    assert not workflow.status().busy
    await workflow.start(Phase.REQUIREMENTS)  # still usable
