from pathlib import Path

from aise.core import AgentRunner, Message, ScriptedLLM
from aise.phases.requirements import (
    Analysis,
    Draft,
    Question,
    RequirementDraft,
    RequirementsAgent,
    Review,
)
from aise.phases.requirements.agent import QUESTION_MARKER
from aise.store import Author
from aise.workflow import Phase, Status, Workflow

from .conftest import DESCRIPTION, context, says

WHO = Question(
    text="Is it for one person or several users?",
    why="decides accounts",
    options=["one", "several"],
)
WHERE = Question(text="Command line or web?", why="decides the interface", options=["CLI", "web"])

DRAFT = Draft(
    requirements=[
        RequirementDraft(
            title="Add a task",
            type="functional",
            priority="must",
            source="add tasks",
            acceptance=["A task with a non-empty title appears in the list"],
        ),
        RequirementDraft(
            title="Complete a task",
            type="functional",
            priority="must",
            source="complete them",
            acceptance=["A completed task is marked as done"],
        ),
    ],
    open_questions=["Should deleted tasks be recoverable?"],
)


async def test_vague_description_gets_blocking_questions_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(Analysis(blocking=[WHO, WHERE]))])
    ctx = context(tmp_path, llm)

    outcome = await RequirementsAgent().draft(ctx)

    assert outcome.questions == [WHO.text, WHERE.text]
    assert outcome.commit is None
    assert QUESTION_MARKER in outcome.summary
    assert "decides accounts" in outcome.summary
    assert not (ctx.workspace.root / "requirements.md").exists()
    assert DESCRIPTION in (llm.calls[0].messages[-1].content or "")


async def test_answers_lead_to_committed_requirements(tmp_path: Path) -> None:
    asked = Message(role="assistant", content=f"{QUESTION_MARKER} I need answers first")
    llm = ScriptedLLM([says(Analysis()), says(DRAFT), says(Review())])
    ctx = context(tmp_path, llm, conversation=[asked])

    outcome = await RequirementsAgent().revise(ctx, "One person, on the command line.")

    assert outcome.commit is not None
    assert outcome.commit.files == ["requirements.md"]
    doc = ctx.workspace.requirements()
    assert [r.id for r in doc.requirements] == ["REQ-1", "REQ-2"]
    assert doc.open_questions == ["Should deleted tasks be recoverable?"]
    writer_task = llm.calls[1].messages[-1].content or ""
    assert DESCRIPTION in writer_task
    assert "One person, on the command line." in writer_task


async def test_after_two_question_rounds_the_writer_proceeds(tmp_path: Path) -> None:
    rounds = [
        Message(role="assistant", content=f"{QUESTION_MARKER} round 1"),
        Message(role="user", content="One person."),
        Message(role="assistant", content=f"{QUESTION_MARKER} round 2"),
    ]
    llm = ScriptedLLM([says(Analysis(blocking=[WHERE])), says(DRAFT), says(Review())])
    ctx = context(tmp_path, llm, conversation=rounds)

    outcome = await RequirementsAgent().revise(ctx, "Not sure yet.")

    assert outcome.questions == []
    assert outcome.commit is not None
    assert WHERE.text in ctx.workspace.requirements().open_questions
    previous_answers = llm.calls[0].messages[-1].content or ""
    assert "One person." in previous_answers and "Not sure yet." in previous_answers


async def test_a_clear_description_is_drafted_directly(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(Analysis()), says(DRAFT), says(Review())])
    ctx = context(tmp_path, llm)

    outcome = await RequirementsAgent().draft(ctx)

    assert outcome.questions == []
    assert outcome.commit is not None
    assert "2 requirements" in outcome.summary


async def test_through_the_workflow_questions_mean_needs_input(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(Analysis(blocking=[WHO]))])
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description=DESCRIPTION,
        agents={Phase.REQUIREMENTS: RequirementsAgent()},
        runner=AgentRunner(llm),
        developer=Author(kind="developer", name="Ada"),
    )

    await workflow.start(Phase.REQUIREMENTS)

    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert state.status is Status.NEEDS_INPUT
    assert state.questions == [WHO.text]
