from pathlib import Path

from fastapi.testclient import TestClient

from aise.store import Author, FileChange
from aise.web.projects import ProjectRegistry

from .conftest import make_client, make_settings

HOSTILE = "<script>alert('x')</script>"


def setup_project(client: TestClient) -> tuple[str, ProjectRegistry]:
    slug = str(
        client.post("/projects", data={"name": "Todo", "description": "x"}).headers["location"]
    ).removeprefix("/p/")
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    for phase in ("requirements", "design", "code", "tests"):
        client.post(f"/p/{slug}/phases/{phase}/start")
        client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]
        client.post(f"/p/{slug}/phases/{phase}/approve")
    return slug, registry


def test_requirements_tab_renders_cards(client: TestClient) -> None:
    slug, _ = setup_project(client)

    tab = client.get(f"/p/{slug}/tabs/requirements").text

    assert 'class="req-card"' in tab
    assert "REQ-1" in tab
    assert "Add a task" in tab
    assert "An empty title is rejected" in tab
    assert f'hx-get="/p/{slug}/trace/REQ-1"' in tab


def test_malformed_requirements_show_the_error_line(client: TestClient) -> None:
    slug, registry = setup_project(client)
    workspace = registry.get(slug).workflow.workspace
    workspace.save(
        [FileChange(path="requirements.md", content="---\nproject: x\n---\n\n## nope\n")],
        Author(kind="developer", name="Ada"),
        "break it",
    )

    response = client.get(f"/p/{slug}/tabs/requirements")

    assert response.status_code == 200
    assert "requirements.md:5" in response.text


def test_diagrams_tab_contains_mermaid_sources_as_text(client: TestClient) -> None:
    slug, _ = setup_project(client)

    tab = client.get(f"/p/{slug}/tabs/diagrams").text

    assert "design/class.mmd" in tab
    assert '<pre class="mermaid">' in tab
    assert "classDiagram" in tab


def test_code_tab_lists_source_test_and_deployment_files(client: TestClient) -> None:
    slug, _ = setup_project(client)

    tab = client.get(f"/p/{slug}/tabs/code").text

    assert "src/app/task.py" in tab
    assert "tests/test_task.py" in tab
    assert ".gitkeep" not in tab


def test_raw_returns_plain_text_now_and_at_an_older_commit(client: TestClient) -> None:
    slug, registry = setup_project(client)
    workspace = registry.get(slug).workflow.workspace
    old_sha = workspace.history("src/app/task.py", limit=1)[0].sha
    workspace.save(
        [FileChange(path="src/app/task.py", content="changed = True\n")],
        Author(kind="developer", name="Ada"),
        "edit",
    )

    now = client.get(f"/p/{slug}/raw/src/app/task.py")
    before = client.get(f"/p/{slug}/raw/src/app/task.py", params={"at": old_sha})

    assert now.headers["content-type"].startswith("text/plain")
    assert now.headers["x-content-type-options"] == "nosniff"
    assert now.text == "changed = True\n"
    assert "class Task" in before.text


def test_raw_of_a_file_missing_at_that_commit_is_404(client: TestClient) -> None:
    slug, registry = setup_project(client)
    first = registry.get(slug).workflow.workspace.history()[-1].sha

    assert client.get(f"/p/{slug}/raw/src/app/task.py", params={"at": first}).status_code == 404


def test_unsafe_paths_are_rejected(client: TestClient) -> None:
    slug, _ = setup_project(client)

    for path in (".git/config", ".aise/project.toml", "src/../.git/config"):
        assert client.get(f"/p/{slug}/raw/{path}").status_code in (400, 404), path
    assert client.get(f"/p/{slug}/raw/src/app/task.py", params={"at": "HEAD"}).status_code == 400


def test_hostile_content_is_escaped_in_every_tab(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        slug, registry = setup_project(client)
        workspace = registry.get(slug).workflow.workspace
        doc = workspace.requirements()
        doc.requirements[0].title = HOSTILE
        workspace.save_requirements(doc, Author(kind="agent", name="x"), "x")
        workspace.save(
            [
                FileChange(
                    path="design/evil.mmd", content=f"classDiagram\n  class A\n%% {HOSTILE}\n"
                ),
                FileChange(path="src/app/evil.py", content=f"# {HOSTILE}\n"),
            ],
            Author(kind="agent", name="x"),
            "hostile",
        )

        tabs = [
            client.get(f"/p/{slug}/tabs/{tab}").text for tab in ("requirements", "diagrams", "code")
        ]

    for tab in tabs:
        assert HOSTILE not in tab
    assert "&lt;script&gt;" in tabs[0]
    assert "&lt;script&gt;" in tabs[1]


def test_project_page_offers_the_tabs(client: TestClient) -> None:
    slug, _ = setup_project(client)

    page = client.get(f"/p/{slug}?phase=requirements").text

    for phase in ("requirements", "design", "code", "tests", "deployment"):
        assert f'href="/p/{slug}?phase={phase}"' in page  # the pipeline links every phase
    assert f'hx-get="/p/{slug}/tabs/requirements"' in page  # the open phase shows its artefact
    design = client.get(f"/p/{slug}?phase=design").text
    assert f'hx-get="/p/{slug}/tabs/diagrams"' in design
