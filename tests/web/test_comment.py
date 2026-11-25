"""Click-to-comment on diagram elements (P3): the element index in the tab and the comment route."""

import json
import re
from pathlib import Path

from aise.core import Completion, Message
from aise.workflow import Phase

from ..phases.refinement.test_agent_refine import RENAME
from .test_refinement_story import designed_project, registry, wait

ANSWER = Completion(
    message=Message(role="assistant", content="Task is an entity because of D-1."),
    model="scripted",
)


def test_each_figure_carries_its_element_index(tmp_path: Path) -> None:
    with designed_project(tmp_path) as client:
        tab = client.get("/p/todo/tabs/diagrams").text

    indexes = {
        path: json.loads(raw.replace("&#34;", '"').replace("&quot;", '"'))
        for path, raw in re.findall(
            r'<figure class="diagram" data-path="([^"]+)" data-elements="([^"]*)"', tab
        )
    }
    assert indexes["design/class.mmd"]["Task"] == "class:Task"
    assert indexes["design/use-case.mmd"]["UC_1"] == "UC-1"
    assert indexes["design/deployment.mmd"]["n_Laptop"] == "node:Laptop"
    assert "refer to it in the conversation" in tab


def test_request_change_on_an_element_creates_a_focused_proposal(tmp_path: Path) -> None:
    with designed_project(tmp_path, RENAME) as client:
        response = client.post(
            "/p/todo/phases/design/comment",
            data={"address": "class:Task", "message": "Call it TodoItem", "mode": "change"},
        )
        wait(client)
        workflow = registry(client).get("todo").workflow
        proposal = workflow.proposal(Phase.DESIGN)
        said = workflow.conversations.read(Phase.DESIGN)

    assert response.status_code == 202
    assert proposal is not None
    assert any("[focus: class:Task] Call it TodoItem" in (m.content or "") for m in said)


def test_ask_about_an_element_answers_without_changing_anything(tmp_path: Path) -> None:
    with designed_project(tmp_path, ANSWER) as client:
        workflow = registry(client).get("todo").workflow
        artefacts = {p: workflow.workspace.read(p) for p in workflow.workspace.files()}
        response = client.post(
            "/p/todo/phases/design/comment",
            data={"address": "class:Task", "message": "Why an <entity>?", "mode": "ask"},
        )
        after = {p: workflow.workspace.read(p) for p in workflow.workspace.files()}
        said = workflow.conversations.read(Phase.DESIGN)

    assert response.status_code == 200
    assert "Task is an entity because of D-1." in response.text
    assert after == artefacts
    assert said[-2].content == "[focus: class:Task] Why an <entity>?"
    assert said[-1].content == "Task is an entity because of D-1."


def test_bad_comments_are_refused(tmp_path: Path) -> None:
    with designed_project(tmp_path) as client:
        bad = [
            {"address": "class:Due Date", "message": "x", "mode": "ask"},
            {"address": "<script>", "message": "x", "mode": "change"},
            {"address": "class:Task", "message": "  ", "mode": "ask"},
            {"address": "class:Task", "message": "x", "mode": "delete"},
        ]
        codes = [client.post("/p/todo/phases/design/comment", data=d).status_code for d in bad]

    assert codes == [400, 400, 400, 400]
