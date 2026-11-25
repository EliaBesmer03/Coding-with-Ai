"""P3 through the web app: change request → proposal panel → accept / discard; self-review."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import BaseModel

from aise.core import Completion
from aise.phases.design.model import Operation
from aise.phases.refinement.agent import Suggestion, Suggestions
from aise.phases.refinement.edits import AddOperation
from aise.web.app import Settings
from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, Status

from ..phases.design.test_integration import requirements_then_design
from ..phases.refinement.test_agent_refine import RENAME
from .conftest import make_client


@contextmanager
def designed_project(tmp_path: Path, *then: BaseModel | Completion) -> Iterator[TestClient]:
    """A project with approved requirements and a drafted design; `then` = later answers."""
    settings = Settings(
        workspaces=tmp_path / "workspaces",
        showcases=tmp_path / "showcases",
        stand_in=False,
        llm=requirements_then_design(*then),
        heartbeat_s=0.05,
    )
    with make_client(settings) as client:
        client.post("/projects", data={"name": "Todo", "description": "A todo app."})
        client.post("/p/todo/phases/requirements/start")
        wait(client)
        client.post("/p/todo/phases/requirements/approve")
        client.post("/p/todo/phases/design/start")
        wait(client)
        yield client


def registry(client: TestClient) -> ProjectRegistry:
    return client.app.state.projects  # type: ignore[attr-defined,no-any-return]


def wait(client: TestClient) -> None:
    client.portal.call(registry(client).get("todo").wait)  # type: ignore[union-attr]


def test_a_requested_change_is_shown_as_a_proposal_and_accepted(tmp_path: Path) -> None:
    plan = RENAME.model_copy(update={"explanation": "<b>Clearer</b> name"})
    with designed_project(tmp_path, plan) as client:
        client.post("/p/todo/phases/design/revise", data={"instruction": "Call it TodoItem"})
        wait(client)
        rail = client.get("/p/todo/rail").text
        step = client.get("/p/todo/step/design").text
        tab = client.get("/p/todo/tabs/diagrams").text
        after = client.get("/p/todo/phases/design/proposal/0/after/design/class.mmd").text
        before = client.get("/p/todo/phases/design/proposal/0/before/design/class.mmd").text
        accepted = client.post("/p/todo/phases/design/proposal/accept/0")
        workflow = registry(client).get("todo").workflow
        class_view = workflow.workspace.read("design/class.mmd")
        tab_after = client.get("/p/todo/tabs/diagrams").text

    assert "proposal waiting" in rail
    assert "A proposal is waiting for your decision" in step
    assert "/phases/design/approve" not in step  # approving waits for the decision
    assert "&lt;b&gt;Clearer&lt;/b&gt; name" in tab and "<b>Clearer</b>" not in tab
    assert "Renamed: class:Task → class:TodoItem" in tab
    assert 'data-after="/p/todo/phases/design/proposal/0/after/design/class.mmd"' in tab
    assert 'hx-post="/p/todo/phases/design/proposal/accept/0"' in tab
    assert "class Task {" in before and "class TodoItem {" in after
    assert accepted.status_code == 200
    assert "proposal waiting" not in accepted.text
    assert "class TodoItem {" in class_view
    assert workflow.proposal(Phase.DESIGN) is None
    assert "proposal/accept" not in tab_after


def test_discarding_leaves_the_design_as_it_was(tmp_path: Path) -> None:
    with designed_project(tmp_path, RENAME) as client:
        workflow = registry(client).get("todo").workflow
        before = workflow.workspace.read("design/class.mmd")
        client.post("/p/todo/phases/design/revise", data={"instruction": "Call it TodoItem"})
        wait(client)
        discarded = client.post("/p/todo/phases/design/proposal/discard")
        rail = client.get("/p/todo/step/design").text

    assert discarded.status_code == 200
    assert workflow.workspace.read("design/class.mmd") == before
    assert workflow.proposal(Phase.DESIGN) is None
    assert "/phases/design/approve" in rail


def test_review_design_button_creates_independent_options(tmp_path: Path) -> None:
    reopen = Suggestion(
        title="Allow reopening",
        rationale="Completing by mistake cannot be undone.",
        edits=[AddOperation(class_name="Task", operation=Operation(name="reopen"))],
    )
    with designed_project(tmp_path, Suggestions(suggestions=[reopen])) as client:
        tab = client.get("/p/todo/step/design").text
        started = client.post("/p/todo/phases/design/self-review")
        wait(client)
        panel = client.get("/p/todo/phases/design/proposal").text
        state = registry(client).get("todo").workflow.status().phases[Phase.DESIGN]

    assert 'hx-post="/p/todo/phases/design/self-review"' in tab
    assert started.status_code == 202
    assert "Allow reopening" in panel and "Completing by mistake" in panel
    assert state.status is Status.IN_REVIEW and state.proposal_id is not None


def test_no_proposal_and_bad_requests(tmp_path: Path) -> None:
    with designed_project(tmp_path) as client:
        panel = client.get("/p/todo/phases/design/proposal").text
        missing = client.post("/p/todo/phases/design/proposal/discard")
        bad_side = client.get("/p/todo/phases/design/proposal/0/sideways/design/class.mmd")
        no_option = client.get("/p/todo/phases/design/proposal/3/after/design/class.mmd")

    assert "No proposal" in panel
    assert missing.status_code == 409
    assert bad_side.status_code == 404
    assert no_option.status_code == 404
