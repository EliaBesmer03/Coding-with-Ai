import json
from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient

from aise.core import Completion, Message, ScriptedLLM, ToolCall
from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, Status

from .conftest import make_client, make_settings


def calls(tool: str, **arguments: str) -> Completion:
    call = ToolCall(id=f"call-{tool}", name=tool, arguments=json.dumps(arguments))
    return Completion(message=Message(role="assistant", tool_calls=[call]), model="scripted")


def says(text: str) -> Completion:
    return Completion(message=Message(role="assistant", content=text), model="scripted")


def chat_client(tmp_path: Path, script: list[Completion]) -> Iterator[TestClient]:
    with make_client(make_settings(tmp_path, llm=ScriptedLLM(script))) as client:
        yield client


def create(client: TestClient) -> str:
    response = client.post("/projects", data={"name": "Todo", "description": "x"})
    return str(response.headers["location"]).removeprefix("/p/")


def wait(client: TestClient, slug: str) -> None:
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]


def approve(client: TestClient, slug: str, *phases: str) -> None:
    for phase in phases:
        client.post(f"/p/{slug}/phases/{phase}/start")
        wait(client, slug)
        client.post(f"/p/{slug}/phases/{phase}/approve")


def test_a_change_request_shows_the_reply_actions_and_stale_phases(tmp_path: Path) -> None:
    script = [
        calls("change_phase", phase="requirements", instruction="Tasks get a due date"),
        says("I asked the requirements agent; design is now stale."),
    ]
    for client in chat_client(tmp_path, script):
        slug = create(client)
        approve(client, slug, "requirements", "design")

        response = client.post(f"/p/{slug}/chat", data={"message": "Tasks need a due date"})
        pending = response.text
        wait(client, slug)
        panel = client.get(f"/p/{slug}/chat").text
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
        design = registry.get(slug).workflow.status().phases[Phase.DESIGN].status

    assert response.status_code == 202
    assert "Tasks need a due date" in pending
    assert "I asked the requirements agent; design is now stale." in panel
    assert "change_phase(requirements)" in panel
    assert design is Status.STALE


def test_chat_history_is_rendered_on_page_load(tmp_path: Path) -> None:
    for client in chat_client(tmp_path, [says("Hello, I am the orchestrator.")]):
        slug = create(client)
        client.post(f"/p/{slug}/chat", data={"message": "Hi there"})
        wait(client, slug)

        page = client.get(f"/p/{slug}").text

    assert "Hi there" in page
    assert "Hello, I am the orchestrator." in page
    assert 'hx-trigger="sse:chat"' in page
    assert '<option value="design">design</option>' in page


def test_orchestrator_failure_is_a_readable_chat_message(tmp_path: Path) -> None:
    for client in chat_client(tmp_path, []):  # exhausted script = failing model
        slug = create(client)
        client.post(f"/p/{slug}/chat", data={"message": "Hello?"})
        wait(client, slug)

        panel = client.get(f"/p/{slug}/chat").text
        start = client.post(f"/p/{slug}/phases/requirements/start")

    assert "orchestrator failed" in panel
    assert "Traceback" not in panel
    assert start.status_code == 202


def test_empty_messages_are_refused(tmp_path: Path) -> None:
    for client in chat_client(tmp_path, []):
        slug = create(client)

        response = client.post(f"/p/{slug}/chat", data={"message": "   "})

    assert response.status_code == 400


def test_chat_text_is_escaped(tmp_path: Path) -> None:
    for client in chat_client(tmp_path, [says("<img src=x onerror=alert(1)>")]):
        slug = create(client)
        client.post(f"/p/{slug}/chat", data={"message": "<script>alert(2)</script>"})
        wait(client, slug)

        panel = client.get(f"/p/{slug}/chat").text

    assert "<script>alert(2)</script>" not in panel
    assert "<img src=x" not in panel
    assert "&lt;img src=x onerror=alert(1)&gt;" in panel
