"""P7 through the web shell: drift after a hand edit, design follows code, a change record."""

from pathlib import Path

from aise.phases.refinement.agent import RefiningDesignAgent
from aise.workflow import Phase

from ..phases.deployment.conftest import FakeSandbox, reply
from .conftest import make_client, make_settings
from .test_deployment_story import registry, seeded_project, wait

HOSTILE = '<img src=x onerror="alert(1)">'
INTAKE = {
    "kind": "requirement",
    "category": "additive",
    "version_impact": "minor",
    "rationale": "New capability.",
    "earliest_phase": "requirements",
}


def test_maintenance_tab_story(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = seeded_project(client, "todo-cli", [reply(INTAKE)], FakeSandbox())
        project.workflow.agents[Phase.DESIGN] = RefiningDesignAgent()
        slug = project.slug
        page = client.get(f"/p/{slug}/tabs/maintenance").text
        assert "in sync" in page and "project conversation" in page

        service = project.workflow.workspace.root / "src" / "todo_cli" / "service.py"
        service.write_text(
            service.read_text() + "\n\n    def count_open(self) -> int:\n        return 0\n"
        )
        client.portal.call(project.workflow.sync_hand_edits)
        page = client.get(f"/p/{slug}/tabs/maintenance").text
        assert "class:TaskService.count_open" in page and "Design follows code (1)" in page

        assert client.post(f"/p/{slug}/maintenance/design-follows-code").status_code == 202
        wait(client, slug)
        assert project.workflow.proposal(Phase.DESIGN) is not None
        assert "Design proposal ready" in client.get(f"/p/{slug}/tabs/maintenance").text

        client.post(
            f"/p/{slug}/conversation/project",
            data={"mode": "change", "message": f"Due dates {HOSTILE}"},
        )
        wait(client, slug)
        page = client.get(f"/p/{slug}/tabs/maintenance").text
        step = client.get(f"/p/{slug}/step/maintenance").text
        log = client.get(f"/p/{slug}/conversation/project").text
        banner = client.get(f"/p/{slug}/banner").text
        assert "CHG-1" in page and "additive" in page
        assert "Next step of CHG-1" in step and "Run the next step" in step
        assert "CHG-1 opened" in log
        assert "CHG-1" in banner
        assert HOSTILE not in page and "&lt;img src=x" in page


def test_errors_of_background_actions_are_shown(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = seeded_project(client, "todo-cli", [], FakeSandbox())
        client.post(f"/p/{project.slug}/maintenance/continue")
        wait(client, project.slug)
        page = client.get(f"/p/{project.slug}/tabs/maintenance").text
        assert "Not done: there is no open change" in page


def test_empty_change_text_is_refused(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = registry(client).create("Todo", "x")
        assert (
            client.post(f"/p/{project.slug}/maintenance/changes", data={"text": " "}).status_code
            == 400
        )


def test_a_finished_background_action_signals_the_browser_to_refresh(tmp_path: Path) -> None:
    """Found in the expenses walkthrough: after 'Start change' the tab showed its notice and
    stayed there; the intake finished, but nothing told the browser to load the result."""
    import asyncio

    with make_client(make_settings(tmp_path)) as client:
        project = seeded_project(client, "todo-cli", [], FakeSandbox())
        queue: asyncio.Queue[object] = asyncio.Queue()
        project.listeners.add(queue)

        client.post(f"/p/{project.slug}/maintenance/continue")
        wait(client, project.slug)

        signals = [queue.get_nowait() for _ in range(queue.qsize())]
        assert "rail" in signals
