import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from aise.cli import main
from aise.web.app import WEB


def test_start_page_lists_no_projects_at_first(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "No projects yet" in response.text
    assert 'action="/projects"' in response.text


def test_creating_a_project_redirects_to_its_page_and_lists_it(client: TestClient) -> None:
    response = client.post("/projects", data={"name": "Todo App", "description": "A todo list"})

    assert response.status_code == 303
    assert response.headers["location"] == "/p/todo-app"
    listing = client.get("/").text
    assert "Todo App" in listing
    assert 'href="/p/todo-app"' in listing


def test_duplicate_project_names_are_refused_readably(client: TestClient) -> None:
    client.post("/projects", data={"name": "Todo App", "description": "x"})

    response = client.post("/projects", data={"name": "todo app", "description": "y"})

    assert response.status_code == 400
    assert "already exists" in response.text


@pytest.mark.parametrize("name", ["", "   ", "!!!"])
def test_names_without_letters_or_digits_are_refused(client: TestClient, name: str) -> None:
    response = client.post("/projects", data={"name": name, "description": "x"})

    assert response.status_code == 400
    assert "name" in response.text.lower()


def test_stand_in_agents_are_announced(client: TestClient) -> None:
    assert "stand-in agents" in client.get("/").text


def test_vendored_scripts_are_served_locally(client: TestClient) -> None:
    page = client.get("/").text

    for script in ("htmx.min.js", "htmx-sse.min.js", "mermaid.min.js", "codemirror.bundle.js"):
        assert f'src="/static/vendor/{script}"' in page
        assert client.get(f"/static/vendor/{script}").status_code == 200
    assert "cdn" not in page.lower()


def test_own_assets_are_versioned_by_content_so_browsers_load_updates(
    client: TestClient,
) -> None:
    # Without a version in the URL, Safari may keep running a stale app.js after an update.
    page = client.get("/").text

    for asset in ("app.js", "app.css"):
        match = re.search(rf'/static/{re.escape(asset)}\?v=([0-9a-f]{{12}})"', page)
        assert match, f"{asset} has no content version"
        content = (WEB / "static" / asset).read_bytes()
        assert match.group(1) == hashlib.sha256(content).hexdigest()[:12]
        assert client.get(f"/static/{asset}?v={match.group(1)}").status_code == 200


def test_cli_offers_serve_with_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["serve", "--help"])

    assert exited.value.code == 0
    help_text = capsys.readouterr().out
    for option in ("--port", "--workspaces", "--stand-in"):
        assert option in help_text
