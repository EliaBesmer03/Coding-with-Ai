"""The demo story through HTTP: create → three approved phases → change via chat → stale →
edit a diagram → trace → history → export. Stand-in agents, scripted orchestrator."""

import json
import subprocess
from pathlib import Path

from aise.core import Completion, Message, ScriptedLLM, ToolCall
from aise.web.projects import ProjectRegistry

from .conftest import make_client, make_settings


def change_requirements_script() -> ScriptedLLM:
    call = ToolCall(
        id="c1",
        name="change_phase",
        arguments=json.dumps({"phase": "requirements", "instruction": "Tasks get a due date"}),
    )
    return ScriptedLLM(
        [
            Completion(message=Message(role="assistant", tool_calls=[call]), model="scripted"),
            Completion(
                message=Message(
                    role="assistant", content="Requirements updated; design and code are stale."
                ),
                model="scripted",
            ),
        ]
    )


def test_the_demo_story_end_to_end(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, llm=change_requirements_script())
    with make_client(settings) as client:
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]

        def wait() -> None:
            client.portal.call(registry.get("todo").wait)  # type: ignore[union-attr]

        assert (
            client.post("/projects", data={"name": "Todo", "description": "A todo app"}).status_code
            == 303
        )
        for phase in ("requirements", "design", "code"):
            assert client.post(f"/p/todo/phases/{phase}/start").status_code == 202
            wait()
            assert client.post(f"/p/todo/phases/{phase}/approve").status_code == 200

        assert (
            client.post(
                "/p/todo/conversation/project",
                data={"mode": "ask", "message": "Tasks need a due date"},
            ).status_code
            == 202
        )
        wait()
        rail = client.get("/p/todo/rail").text
        assert rail.count("status-stale") == 2  # design and code

        diagram = registry.get("todo").workflow.workspace.read("design/class.mmd")
        saved = client.post(
            "/p/todo/files/design/class.mmd",
            data={"content": diagram.replace("+title: str", "+title: str\n    +due: date")},
        )
        assert "Saved" in saved.text

        trace = client.get("/p/todo/trace/REQ-1").text
        assert "design/class.mmd" in trace and "src/app/task.py" in trace

        history = client.get("/p/todo/history").text
        assert "Edit in aise" in history and "requirements-agent" in history

        exported = client.post("/p/todo/export")
        assert exported.status_code == 200

    bundle = settings.showcases / "todo" / "history.bundle"
    assert (settings.showcases / "todo" / "design" / "class.mmd").exists()
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "--quiet", str(bundle), str(clone)], check=True)
    assert (clone / "requirements.md").exists()


def test_export_over_another_projects_export_is_a_readable_conflict(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    with make_client(settings) as client:
        client.post("/projects", data={"name": "Todo", "description": "x"})
        client.post("/p/todo/export")
        (settings.showcases / "todo" / ".aise" / "project.toml").write_text(
            'name = "Other"\nslug = "other"\ndescription = ""\n'
            "created = 2026-01-01T00:00:00+00:00\n"
        )

        response = client.post("/p/todo/export")

    assert response.status_code == 409
    assert "other" in response.text


def test_the_start_page_offers_export(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        client.post("/projects", data={"name": "Todo", "description": "x"})

        page = client.get("/").text

    assert 'hx-post="/p/todo/export"' in page
