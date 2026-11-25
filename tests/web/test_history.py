import re

from fastapi.testclient import TestClient

from aise.web.projects import ProjectRegistry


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


def wait(client: TestClient, registry: ProjectRegistry, slug: str) -> None:
    client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]


def test_history_lists_commits_with_author_reason_and_files(client: TestClient) -> None:
    slug, _ = setup_project(client, "requirements")

    history = client.get(f"/p/{slug}/history").text

    assert "requirements-agent" in history
    assert "Approve requirements" in history
    assert "requirements.md" in history
    assert re.search(rf'hx-get="/p/{slug}/commits/[0-9a-f]{{40}}"', history)


def test_commit_view_offers_before_and_after_for_each_changed_artefact(
    client: TestClient,
) -> None:
    slug, registry = setup_project(client, "requirements")
    workspace = registry.get(slug).workflow.workspace
    client.post(f"/p/{slug}/phases/requirements/revise", data={"instruction": "Add due dates"})
    wait(client, registry, slug)
    agent_commit = next(c for c in workspace.history() if c.author.name == "requirements-agent")
    parent = workspace.history()[[c.sha for c in workspace.history()].index(agent_commit.sha) + 1]

    view = client.get(f"/p/{slug}/commits/{agent_commit.sha}").text

    assert 'data-path="requirements.md"' in view
    assert f'data-before="/p/{slug}/raw/requirements.md?at={parent.sha}"' in view
    assert f'data-after="/p/{slug}/raw/requirements.md?at={agent_commit.sha}"' in view


def test_a_newly_created_file_has_no_before_side(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    draft = next(
        c
        for c in registry.get(slug).workflow.workspace.history()
        if c.author.name == "requirements-agent"
    )

    view = client.get(f"/p/{slug}/commits/{draft.sha}").text

    assert 'data-path="requirements.md"' in view
    assert 'data-before=""' in view


def test_workflow_files_are_listed_but_not_diffed(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    status_commit = registry.get(slug).workflow.workspace.history(limit=1)[0]

    view = client.get(f"/p/{slug}/commits/{status_commit.sha}").text

    assert ".aise/workflow.json" in view
    assert 'data-path=".aise/workflow.json"' not in view


def test_review_shows_what_changed_since_the_last_approval(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements", "design")
    approved = registry.get(slug).workflow.status().phases
    approved_sha = approved["design"].approved_sha  # type: ignore[index]
    client.post(f"/p/{slug}/phases/design/revise", data={"instruction": "Add a Priority enum"})
    wait(client, registry, slug)

    review = client.get(f"/p/{slug}/phases/design/review").text

    assert 'data-path="design/class.mmd"' in review
    assert f'data-before="/p/{slug}/raw/design/class.mmd?at={approved_sha}"' in review
    assert f'data-after="/p/{slug}/raw/design/class.mmd"' in review
    assert "changed since approval" in review


def test_review_of_a_never_approved_phase_has_an_empty_before(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    client.post(f"/p/{slug}/phases/design/start")
    wait(client, registry, slug)

    review = client.get(f"/p/{slug}/phases/design/review").text

    assert 'data-path="design/class.mmd"' in review
    assert 'data-before=""' in review


def test_the_rail_offers_review_for_phases_in_review(client: TestClient) -> None:
    slug, registry = setup_project(client, "requirements")
    client.post(f"/p/{slug}/phases/design/start")
    wait(client, registry, slug)

    assert f'hx-get="/p/{slug}/phases/design/review"' in client.get(f"/p/{slug}/step/design").text


def test_bad_inputs_are_rejected(client: TestClient) -> None:
    slug, _ = setup_project(client)

    assert client.get(f"/p/{slug}/commits/HEAD").status_code == 400
    assert client.get(f"/p/{slug}/commits/{'a' * 40}").status_code == 404
    assert client.get(f"/p/{slug}/phases/marketing/review").status_code == 404
