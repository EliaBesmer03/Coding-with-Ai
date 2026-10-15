from fastapi.testclient import TestClient

from aise.web.projects import ProjectRegistry


def setup_project(client: TestClient, *phases: str) -> str:
    slug = str(
        client.post("/projects", data={"name": "Todo", "description": "x"}).headers["location"]
    ).removeprefix("/p/")
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    for phase in phases:
        client.post(f"/p/{slug}/phases/{phase}/start")
        client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]
        client.post(f"/p/{slug}/phases/{phase}/approve")
    return slug


def test_trace_panel_follows_a_requirement_through_design_code_and_tests(
    client: TestClient,
) -> None:
    slug = setup_project(client, "requirements", "design", "code", "tests")

    panel = client.get(f"/p/{slug}/trace/REQ-1").text

    assert "requirements.md:6" in panel  # definition
    positions = [
        panel.index(text) for text in ("class:Task", "src/app/task.py", "tests/test_task.py")
    ]
    assert positions == sorted(positions)  # flow order: design → code → tests
    assert f'hx-get="/p/{slug}/edit/src/app/task.py"' in panel
    assert "fully covered" in panel


def test_gaps_are_shown_for_a_requirement_without_tests(client: TestClient) -> None:
    slug = setup_project(client, "requirements", "design", "code")

    panel = client.get(f"/p/{slug}/trace/REQ-1").text

    assert "missing: test" in panel


def test_unknown_ids_say_so(client: TestClient) -> None:
    slug = setup_project(client, "requirements")

    response = client.get(f"/p/{slug}/trace/REQ-42")

    assert response.status_code == 200
    assert "Nothing references REQ-42" in response.text


def test_invalid_ids_are_rejected(client: TestClient) -> None:
    slug = setup_project(client)

    for bad in ("REQ-x", "<script>", "../etc"):
        assert client.get(f"/p/{slug}/trace/{bad}").status_code in (400, 404), bad


def test_design_elements_can_be_traced_too(client: TestClient) -> None:
    slug = setup_project(client, "requirements", "design", "code")

    panel = client.get(f"/p/{slug}/trace/class:Task").text

    assert "src/app/task.py" in panel


def test_the_editor_links_the_files_trace_tags_back(client: TestClient) -> None:
    slug = setup_project(client, "requirements", "design", "code")

    fragment = client.get(f"/p/{slug}/edit/src/app/task.py").text

    assert f'hx-get="/p/{slug}/trace/class:Task"' in fragment
