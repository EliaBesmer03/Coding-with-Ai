from pathlib import Path

from fastapi.testclient import TestClient

from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, Status

BUNDLE = Path(__file__).parents[2] / "src/aise/web/static/vendor/codemirror.bundle.js"


def setup_project(client: TestClient, *phases: str) -> tuple[str, ProjectRegistry]:
    slug = str(
        client.post("/projects", data={"name": "Todo", "description": "x"}).headers["location"]
    ).removeprefix("/p/")
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    for phase in phases:
        client.post(f"/p/{slug}/phases/{phase}/start")
        client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]
        client.post(f"/p/{slug}/phases/{phase}/approve")
    return slug, registry


def test_editor_fragment_points_to_the_text_but_does_not_embed_it(client: TestClient) -> None:
    slug, _ = setup_project(client, "requirements", "design", "code")

    fragment = client.get(f"/p/{slug}/edit/src/app/task.py").text

    assert 'data-path="src/app/task.py"' in fragment
    assert f'data-raw="/p/{slug}/raw/src/app/task.py"' in fragment
    assert f'data-save="/p/{slug}/files/src/app/task.py"' in fragment
    assert "raise ValueError" not in fragment  # content arrives via /raw as plain text


def test_diagram_editor_has_a_live_preview(client: TestClient) -> None:
    slug, _ = setup_project(client, "requirements", "design")

    fragment = client.get(f"/p/{slug}/edit/design/class.mmd").text

    assert 'class="diagram-preview"' in fragment


def test_saving_requirements_makes_the_approved_design_stale(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design")
    workspace = registry.get(slug).workflow.workspace
    text = workspace.read("requirements.md").replace("Add a task", "Add a task quickly")

    response = client.post(f"/p/{slug}/files/requirements.md", data={"content": text})

    assert response.status_code == 200
    assert "Saved" in response.text
    last = workspace.history(limit=2)
    assert any(c.author.kind == "developer" and c.files == ["requirements.md"] for c in last)
    assert registry.get(slug).workflow.status().phases[Phase.DESIGN].status is Status.STALE


def test_saving_code_marks_design_drift(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design", "code")

    client.post(f"/p/{slug}/files/src/app/task.py", data={"content": "class Task:\n    pass\n"})

    design = registry.get(slug).workflow.status().phases[Phase.DESIGN]
    assert design.drift_suspected is not None


def test_saving_unchanged_content_is_not_an_error(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    text = registry.get(slug).workflow.workspace.read("requirements.md")

    response = client.post(f"/p/{slug}/files/requirements.md", data={"content": text})

    assert response.status_code == 200
    assert "No changes" in response.text


def test_saving_to_unsafe_paths_is_refused(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    workspace = registry.get(slug).workflow.workspace
    commits = len(workspace.history())

    for path in (".aise/workflow.json", ".git/config", "notes.txt"):
        response = client.post(f"/p/{slug}/files/{path}", data={"content": "x"})
        assert response.status_code == 400, path

    assert len(workspace.history()) == commits


def test_sync_adopts_edits_made_outside_aise(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design", "code")
    workspace = registry.get(slug).workflow.workspace
    (workspace.root / "src/app/task.py").write_text("class Task:\n    edited = True\n")

    first = client.post(f"/p/{slug}/sync")
    second = client.post(f"/p/{slug}/sync")

    assert "src/app/task.py" in first.text
    assert "No changes" in second.text
    assert registry.get(slug).workflow.status().phases[Phase.DESIGN].drift_suspected is not None


def test_the_rail_offers_sync(client: TestClient) -> None:
    slug, _ = setup_project(client)

    assert f'hx-post="/p/{slug}/sync"' in client.get(f"/p/{slug}").text


def test_the_bundle_exposes_the_editor_api() -> None:
    bundle = BUNDLE.read_text()

    assert "aiseEditor" in bundle
    assert "mergeView" in bundle


def test_saving_says_which_phases_now_follow_the_edit(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design")
    workspace = registry.get(slug).workflow.workspace
    text = workspace.read("requirements.md").replace("Add a task", "Add a task quickly")

    response = client.post(f"/p/{slug}/files/requirements.md", data={"content": text})

    assert "now out of date" in response.text
    assert f'href="/p/{slug}?phase=design"' in response.text


def test_a_hand_edit_to_code_points_to_the_design_comparison(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design", "code")
    workspace = registry.get(slug).workflow.workspace
    text = workspace.read("src/app/task.py") + "\n# tweak\n"

    response = client.post(f"/p/{slug}/files/src/app/task.py", data={"content": text})

    assert "may no longer match the design" in response.text
    assert f'href="/p/{slug}?phase=maintenance"' in response.text


def test_the_automatic_sync_waits_quietly_while_a_phase_runs(client: TestClient) -> None:
    """Found in the habit-tracker walkthrough: switching back to the browser while P1 ran showed
    'another operation is still running' as an error toast, because returning to the window
    checks for outside edits. That check must simply wait for the running step."""
    slug, registry = setup_project(client)
    project = registry.get(slug)

    class Running:
        def done(self) -> bool:
            return False

    project.operation = Running()  # type: ignore[assignment]
    response = client.post(f"/p/{slug}/sync")
    project.operation = None

    assert response.status_code == 200
    assert "after the running step" in response.text
