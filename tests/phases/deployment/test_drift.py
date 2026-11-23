"""deployment_drift (P7 interface): pure, cheap, changes nothing, names repair options."""

import json
from pathlib import Path

from aise.adapters.python import PythonAdapter
from aise.phases.deployment import deployment_drift
from aise.store import FileChange
from aise.workflow import Phase
from tests.phases.deployment.conftest import DEVELOPER, approved_workflow, reply

NO_REVIEW = reply({"findings": []})


async def deployed(tmp_path: Path, case: str):  # type: ignore[no-untyped-def]
    workflow, _, _ = approved_workflow(tmp_path, case, [reply({}), NO_REVIEW])
    await workflow.start(Phase.DEPLOYMENT)
    return workflow


def layers(workflow) -> dict[str, list[str]]:  # type: ignore[no-untyped-def]
    drift = deployment_drift(workflow.workspace, PythonAdapter())
    result: dict[str, list[str]] = {}
    for item in drift.items:
        result.setdefault(item.layer, []).append(item.subject)
    return result


def snapshot(workflow) -> dict[str, bytes]:  # type: ignore[no-untyped-def]
    root = workflow.workspace.root
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


async def test_fresh_deployment_is_in_sync_and_drift_changes_nothing(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "library-web")
    before = snapshot(workflow)
    drift = deployment_drift(workflow.workspace, PythonAdapter())
    assert drift.in_sync, drift.items
    assert snapshot(workflow) == before


async def test_never_deployed_project_is_in_sync(tmp_path: Path) -> None:
    workflow, _, _ = approved_workflow(tmp_path, "todo-cli", [])
    assert deployment_drift(workflow.workspace, PythonAdapter()).in_sync


async def test_hand_edited_compose_can_be_adopted_and_stales_evidence(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "library-web")
    compose = workflow.workspace.root / "deploy" / "docker-compose.yml"
    compose.write_text(compose.read_text().replace('"10s"', '"30s"', 1))
    await workflow.sync_hand_edits()
    drift = deployment_drift(workflow.workspace, PythonAdapter())
    files = [i for i in drift.items if i.layer == "plan_files"]
    assert files[0].subject == "deploy/docker-compose.yml"
    assert "adopt_hand_edit" in files[0].repair_options
    evidence = [i for i in drift.items if i.layer == "evidence"]
    assert evidence and evidence[0].repair_options == ["reverify"]


async def test_hostile_hand_edit_is_reported_as_security_drift(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "library-web")
    compose = workflow.workspace.root / "deploy" / "docker-compose.yml"
    service = '  "application-container":\n'
    compose.write_text(compose.read_text().replace(service, service + '    "privileged": true\n'))
    await workflow.sync_hand_edits()
    messages = [i.message for i in deployment_drift(workflow.workspace, PythonAdapter()).items]
    assert any("compose-forbidden" in message for message in messages)


async def test_hand_edited_script_cannot_be_adopted(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "todo-cli")
    run = workflow.workspace.root / "deploy" / "run.sh"
    run.write_text(run.read_text() + "echo hi\n")
    await workflow.sync_hand_edits()
    items = [
        i
        for i in deployment_drift(workflow.workspace, PythonAdapter()).items
        if i.layer == "plan_files"
    ]
    assert items[0].subject == "deploy/run.sh" and "adopt_hand_edit" not in items[0].repair_options


async def test_design_change_to_the_deployment_view_is_design_drift(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "library-web")
    design = json.loads(workflow.workspace.read("design/design.json"))
    for node in design["nodes"]:
        if node["name"] == "Browser":
            node["connects_to"] = [{"node": "ApplicationContainer", "protocol": "HTTP"}]
    workflow.workspace.save(
        [FileChange(path="design/design.json", content=json.dumps(design, indent=2) + "\n")],
        DEVELOPER,
        "switch the browser link to HTTP",
    )
    found = layers(workflow)
    assert "node:ApplicationContainer" in found.get("design_plan", [])
    assert "evidence" in found


async def test_runtime_change_is_runtime_drift(tmp_path: Path) -> None:
    workflow = await deployed(tmp_path, "library-web")
    pyproject = workflow.workspace.read("pyproject.toml")
    workflow.workspace.save(
        [
            FileChange(
                path="pyproject.toml",
                content=pyproject.replace("port = 8000", "port = 9000").replace(
                    "0.0.0.0:8000", "0.0.0.0:9000"
                ),
            )
        ],
        DEVELOPER,
        "move to port 9000",
    )
    found = layers(workflow)
    assert "node:ApplicationContainer" in found.get("runtime_plan", [])
    assert "plan_files" not in found  # attributed to the runtime change, not to hand edits
