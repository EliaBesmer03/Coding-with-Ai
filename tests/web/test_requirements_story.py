"""P1 through the web app with the real requirements agent (scripted model)."""

import json
from pathlib import Path

from aise.core import Completion, Message, ScriptedLLM
from aise.phases.requirements import Analysis, Draft, Question, RequirementDraft, Review
from aise.web.app import Settings
from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, Status, Workflow

from .conftest import make_client


def says(content: str) -> Completion:
    return Completion(message=Message(role="assistant", content=content), model="scripted")


def model(value: Analysis | Draft | Review) -> Completion:
    return says(json.dumps(value.model_dump()))


def settings(tmp_path: Path, llm: ScriptedLLM, stand_in: bool = False) -> Settings:
    return Settings(
        workspaces=tmp_path / "workspaces",
        showcases=tmp_path / "showcases",
        stand_in=stand_in,
        llm=llm,
        heartbeat_s=0.05,
    )


WHO = Question(text="One person or several users?", why="decides accounts")
DRAFT = Draft(
    requirements=[
        RequirementDraft(
            title="Add a task",
            type="functional",
            priority="must",
            source="add tasks",
            acceptance=["A task with a title appears in the list"],
        )
    ]
)


def workflow_of(registry: ProjectRegistry) -> Workflow:
    return registry.get("todo").workflow


def test_questions_answers_draft_and_approval_over_http(tmp_path: Path) -> None:
    llm = ScriptedLLM(
        [
            model(Analysis(blocking=[WHO])),  # start: analyst asks
            model(Analysis()),  # revise: analyst is satisfied
            model(DRAFT),  # writer
            model(Review()),  # critic
        ]
    )
    with make_client(settings(tmp_path, llm)) as client:
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]

        def wait() -> None:
            client.portal.call(registry.get("todo").wait)  # type: ignore[union-attr]

        client.post("/projects", data={"name": "Todo", "description": "A todo app to add tasks."})
        client.post("/p/todo/phases/requirements/start")
        wait()
        asked = client.get("/p/todo/step/requirements").text
        rail = client.get("/p/todo/rail").text
        composer = client.get("/p/todo/composer/requirements").text
        answered = client.post(
            "/p/todo/conversation/requirements",
            data={"mode": "answer", "answers": "One person, on the command line."},
        )
        wait()
        entries = workflow_of(registry).conversations.entries(Phase.REQUIREMENTS)
        instruction = next(e.content for e in entries if e.role == "user")
        approved = client.post("/p/todo/phases/requirements/approve")
        workflow = registry.get("todo").workflow

    assert "One person or several users?" in asked
    assert "needs input" in rail
    assert 'value="answer"' in composer and "One person or several users?" in composer
    assert answered.status_code == 202
    assert "1. One person or several users?" in instruction
    assert "Answer: One person, on the command line." in instruction
    assert approved.status_code == 200
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.APPROVED
    doc = workflow.workspace.requirements()
    assert [(r.id, r.title) for r in doc.requirements] == [("REQ-1", "Add a task")]


def test_banner_names_only_the_phases_that_are_still_stand_ins(tmp_path: Path) -> None:
    with make_client(settings(tmp_path, ScriptedLLM([]))) as client:
        page = client.get("/").text

    assert "stand-in agents" not in page  # every phase, deployment included, is real now


def test_stand_in_mode_keeps_every_phase_on_stand_ins(tmp_path: Path) -> None:
    with make_client(settings(tmp_path, ScriptedLLM([]), stand_in=True)) as client:
        client.post("/projects", data={"name": "Todo", "description": "x"})
        client.post("/p/todo/phases/requirements/start")
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
        client.portal.call(registry.get("todo").wait)  # type: ignore[union-attr]
        page = client.get("/").text
        state = registry.get("todo").workflow.status().phases[Phase.REQUIREMENTS].status

    assert state is Status.IN_REVIEW  # the stand-in drafted without any model call
    assert "stand-in agents: requirements, design, code, tests, deployment" in page
