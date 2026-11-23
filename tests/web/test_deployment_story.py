"""P6 through the web shell: start, inspect the Deploy tab, verify, approve; escaped evidence."""

from pathlib import Path

from fastapi.testclient import TestClient

from aise.core import ScriptedLLM
from aise.phases.deployment import DeploymentAgent, load_deployment_report
from aise.store import FileChange
from aise.web.projects import Project, ProjectRegistry
from aise.workflow import Phase, Status

from ..phases.deployment.conftest import DEVELOPER, SOURCES, FakeSandbox, reply
from .conftest import make_client, make_settings

HOSTILE = '<img src=x onerror="alert(1)">'
TODO_PLAN = {
    "probes": [
        {"kind": "cli", "args": ["add", "Buy milk"], "stdout_contains": "1", "sources": ["REQ-1"]},
        {"kind": "cli", "args": ["list"], "stdout_contains": "Buy milk", "sources": ["REQ-2"]},
    ]
}


def registry(client: TestClient) -> ProjectRegistry:
    return client.app.state.projects  # type: ignore[attr-defined,no-any-return]


def wait(client: TestClient, slug: str) -> None:
    client.portal.call(registry(client).get(slug).wait)  # type: ignore[union-attr]


def seeded_project(client: TestClient, case: str, script: list, sandbox: FakeSandbox) -> Project:  # type: ignore[type-arg]
    """Seed a stored showcase with approved P1-P5 and the real P6 agent on a fake sandbox."""
    project = registry(client).create(case, "seeded showcase")
    workflow = project.workflow
    workflow.runner._llm = ScriptedLLM(script)  # type: ignore[attr-defined]
    root = SOURCES / case
    files = {"requirements.md": (root / "requirements.md").read_text()}
    files["pyproject.toml"] = (root / "pyproject.toml").read_text()
    for path in sorted([*(root / "design").glob("*"), *(root / "src").rglob("*")]):
        if path.is_file() and "__pycache__" not in path.parts:
            files[path.relative_to(root).as_posix()] = path.read_text()
    workflow.workspace.save(
        [FileChange(path=p, content=t) for p, t in sorted(files.items())], DEVELOPER, "seed"
    )
    head = workflow.workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE, Phase.TESTS):
        workflow.state.phases[phase].status = Status.APPROVED
        workflow.state.phases[phase].approved_sha = head
    workflow.state.last_seen_sha = head
    workflow._persist(DEVELOPER, "approve seeded phases")  # type: ignore[attr-defined]
    workflow.agents[Phase.DEPLOYMENT] = DeploymentAgent(sandbox)
    return project


def test_deploy_tab_story(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = seeded_project(
            client, "todo-cli", [reply(TODO_PLAN), reply({"findings": []})], FakeSandbox()
        )
        slug = project.slug
        empty = client.get(f"/p/{slug}/tabs/deploy").text
        assert "No deployment exists yet" in empty

        assert client.post(f"/p/{slug}/phases/deployment/start").status_code == 202
        wait(client, slug)
        page = client.get(f"/p/{slug}/tabs/deploy").text
        assert "state-current" in page and "Diagram → deployment" in page
        assert "node:TodoRuntime" in page and "PRB-2" in page and "sh deploy/install.sh" in page
        assert "--help" not in page  # planner probes replace the unfounded baseline probe
        assert f"/p/{slug}/trace/node:TodoRuntime" in page
        assert "Verify" in page

        assert client.post(f"/p/{slug}/phases/deployment/deploy/verify").status_code in (200, 202)
        wait(client, slug)
        report = load_deployment_report(project.workflow.workspace)
        assert report is not None and report.trigger == "reverify"

        assert client.post(f"/p/{slug}/phases/deployment/approve").status_code == 200
        assert project.workflow.status().phases[Phase.DEPLOYMENT].status is Status.APPROVED


def test_failure_evidence_is_escaped_and_offers_the_code_handoff(tmp_path: Path) -> None:
    diagnosis = reply(
        {
            "owner": "code",
            "explanation": f"Crash at start {HOSTILE}",
            "evidence": ["readiness failed"],
            "action": "Fix the startup.",
            "code_instruction": "Read SECRET_KEY lazily.",
        }
    )
    sandbox = FakeSandbox(ready_status=502, logs=f"Traceback {HOSTILE}")
    with make_client(make_settings(tmp_path)) as client:
        project = seeded_project(
            client, "library-web", [reply({}), reply({"findings": []}), diagnosis], sandbox
        )
        slug = project.slug
        client.post(f"/p/{slug}/phases/deployment/start")
        wait(client, slug)
        page = client.get(f"/p/{slug}/tabs/deploy").text
        assert "state-failing" in page and HOSTILE not in page
        assert "&lt;img src=x" in page
        assert "Send DG-" in page and "deploy/send-to-code" in page
        refused = client.post(f"/p/{slug}/phases/deployment/approve")
        assert refused.status_code in (400, 409)


def test_deploy_actions_are_refused_for_other_phases(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = registry(client).create("Todo", "x")
        response = client.post(f"/p/{project.slug}/phases/tests/deploy/verify")
        assert response.status_code == 400
