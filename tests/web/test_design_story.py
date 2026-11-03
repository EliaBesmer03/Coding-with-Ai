"""P2 through the web app with the real design agent (scripted model)."""

from pathlib import Path

from aise.core import ScriptedLLM
from aise.phases.design.agent import CriticReview
from aise.phases.design.model import Decision
from aise.phases.requirements import Analysis, Review
from aise.web.app import Settings
from aise.web.projects import ProjectRegistry
from aise.web.routes.files import is_trace_link
from aise.workflow import Phase, Status

from ..phases.design.conftest import says, stage_outputs, todo_model
from ..phases.design.test_integration import DRAFT
from .conftest import make_client


def settings(tmp_path: Path, llm: ScriptedLLM) -> Settings:
    return Settings(
        workspaces=tmp_path / "workspaces",
        showcases=tmp_path / "showcases",
        stand_in=False,
        llm=llm,
        heartbeat_s=0.05,
    )


def test_design_is_drafted_shown_with_decisions_and_approved_over_http(tmp_path: Path) -> None:
    model = todo_model()
    model.decisions.append(
        Decision(
            id="",
            title="<script>alert(1)</script>",
            decision="Store tasks in SQLite",
            alternatives=["JSON file", "PostgreSQL"],
            elements=["component:Storage"],
            requirements=["NFR-1"],
        )
    )
    llm = ScriptedLLM(
        [says(o) for o in [Analysis(), DRAFT, Review(), *stage_outputs(model), CriticReview()]]
    )
    with make_client(settings(tmp_path, llm)) as client:
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]

        def wait() -> None:
            client.portal.call(registry.get("todo").wait)  # type: ignore[union-attr]

        client.post("/projects", data={"name": "Todo", "description": "A todo app."})
        client.post("/p/todo/phases/requirements/start")
        wait()
        client.post("/p/todo/phases/requirements/approve")
        client.post("/p/todo/phases/design/start")
        wait()
        tab = client.get("/p/todo/tabs/diagrams").text
        approved = client.post("/p/todo/phases/design/approve")
        workflow = registry.get("todo").workflow

    assert workflow.status().phases[Phase.DESIGN].status is Status.APPROVED
    assert approved.status_code == 200
    views = [
        "design/use-case.mmd", "design/class.mmd", "design/sequence-add-task.mmd",
        "design/sequence-complete-task.mmd", "design/component.mmd", "design/deployment.mmd",
    ]  # fmt: skip
    positions = [tab.index(f"<figcaption>{v} ") for v in views]
    assert positions == sorted(positions)  # use cases first, deployment last
    assert "<figcaption>design/design.json" not in tab
    assert "D-1 · Task is an entity" in tab
    assert "D-2 · &lt;script&gt;alert(1)&lt;/script&gt;" in tab
    assert "<script>alert(1)" not in tab
    assert "JSON file" in tab and "PostgreSQL" in tab
    assert 'hx-get="/p/todo/trace/component:Storage"' in tab
    assert 'hx-get="/p/todo/trace/NFR-1"' in tab


def test_only_trace_ids_and_element_addresses_become_links() -> None:
    assert is_trace_link("UC-2") and is_trace_link("class:Task") and is_trace_link("NFR-1")
    assert not is_trace_link("not an address")
    assert not is_trace_link("class:Due Date")
