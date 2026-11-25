import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, PhaseContext, PhaseOutcome, Status

from .conftest import make_client, make_settings


def create(client: TestClient, name: str = "Todo") -> str:
    response = client.post("/projects", data={"name": name, "description": "A todo app"})
    location: str = response.headers["location"]
    return location.removeprefix("/p/")


def wait(client: TestClient, slug: str) -> None:
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    client.portal.call(registry.get(slug).wait)  # type: ignore[union-attr]


def status(client: TestClient, slug: str, phase: Phase) -> Status:
    registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    return registry.get(slug).workflow.status().phases[phase].status


def test_project_page_shows_every_phase_and_the_start_action(client: TestClient) -> None:
    slug = create(client)

    page = client.get(f"/p/{slug}")

    assert page.status_code == 200
    for phase in Phase:
        assert f'id="phase-{phase}"' in page.text
    assert f'hx-post="/p/{slug}/phases/requirements/start"' in page.text
    assert f'hx-post="/p/{slug}/phases/design/start"' not in page.text  # gate closed


def test_start_returns_202_and_finishes_in_the_background(client: TestClient) -> None:
    slug = create(client)

    response = client.post(f"/p/{slug}/phases/requirements/start")
    wait(client, slug)

    assert response.status_code == 202
    assert status(client, slug, Phase.REQUIREMENTS) is Status.IN_REVIEW
    rail = client.get(f"/p/{slug}/rail").text
    step = client.get(f"/p/{slug}/step/requirements").text
    assert "in review" in rail
    assert f'hx-post="/p/{slug}/phases/requirements/approve"' in step


def test_approve_is_immediate_and_opens_the_next_gate(client: TestClient) -> None:
    slug = create(client)
    client.post(f"/p/{slug}/phases/requirements/start")
    wait(client, slug)

    response = client.post(f"/p/{slug}/phases/requirements/approve")

    assert response.status_code == 200
    assert status(client, slug, Phase.REQUIREMENTS) is Status.APPROVED
    assert "status-approved" in response.text
    step = client.get(f"/p/{slug}/step/requirements").text
    assert f'href="/p/{slug}?phase=design"' in step  # go on to the next phase
    assert f'hx-post="/p/{slug}/phases/design/start"' in client.get(f"/p/{slug}/step/design").text


def test_closed_gate_gives_409_with_the_reason(client: TestClient) -> None:
    slug = create(client)

    response = client.post(f"/p/{slug}/phases/design/start")

    assert response.status_code == 409
    assert "requirements must be approved" in response.text


def test_revise_needs_an_instruction(client: TestClient) -> None:
    slug = create(client)
    client.post(f"/p/{slug}/phases/requirements/start")
    wait(client, slug)

    assert (
        client.post(f"/p/{slug}/phases/requirements/revise", data={"instruction": " "}).status_code
        == 400
    )
    response = client.post(
        f"/p/{slug}/phases/requirements/revise", data={"instruction": "Tasks need a due date"}
    )
    wait(client, slug)

    assert response.status_code == 202
    assert status(client, slug, Phase.REQUIREMENTS) is Status.IN_REVIEW


def test_a_second_action_while_one_runs_gives_409(tmp_path: Path) -> None:
    release = asyncio.Event()

    class SlowAgent:
        phase = Phase.REQUIREMENTS

        async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
            await release.wait()
            return PhaseOutcome(summary="done")

        async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
            return PhaseOutcome(summary="done")

        async def discuss(self, ctx: PhaseContext, message: str) -> str:
            return ""

    with make_client(make_settings(tmp_path)) as client:
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
        registry.agents[Phase.REQUIREMENTS] = SlowAgent()
        slug = create(client)

        first = client.post(f"/p/{slug}/phases/requirements/start")
        second = client.post(f"/p/{slug}/phases/requirements/approve")
        client.portal.call(release.set)  # type: ignore[union-attr]
        wait(client, slug)

    assert first.status_code == 202
    assert second.status_code == 409
    assert "still running" in second.text


def test_agent_failure_in_the_background_shows_up_in_the_rail(tmp_path: Path) -> None:
    class BrokenAgent:
        phase = Phase.REQUIREMENTS

        async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
            raise RuntimeError("model unreachable <script>x</script>")

        async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
            raise RuntimeError("unused")

        async def discuss(self, ctx: PhaseContext, message: str) -> str:
            return ""

    with make_client(make_settings(tmp_path)) as client:
        registry: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
        registry.agents[Phase.REQUIREMENTS] = BrokenAgent()
        slug = create(client)

        client.post(f"/p/{slug}/phases/requirements/start")
        wait(client, slug)
        rail = client.get(f"/p/{slug}/step/requirements").text

    assert "model unreachable" in rail
    assert "<script>x</script>" not in rail
    assert f'hx-post="/p/{slug}/phases/requirements/retry"' in rail
    assert status(client, slug, Phase.REQUIREMENTS) is Status.NOT_STARTED


def test_unknown_project_and_phase_give_404(client: TestClient) -> None:
    slug = create(client)

    assert client.get("/p/nope").status_code == 404
    assert client.get("/p/..%2F..%2Fetc").status_code == 404
    assert client.post(f"/p/{slug}/phases/marketing/start").status_code == 404


def test_stale_reason_and_questions_are_rendered(client: TestClient) -> None:
    slug = create(client)
    for phase in ("requirements", "design"):
        client.post(f"/p/{slug}/phases/{phase}/start")
        wait(client, slug)
        client.post(f"/p/{slug}/phases/{phase}/approve")

    client.post(f"/p/{slug}/phases/requirements/revise", data={"instruction": "Add due dates"})
    wait(client, slug)

    rail = client.get(f"/p/{slug}/rail").text
    step = client.get(f"/p/{slug}/step/design").text
    assert "stale" in rail
    assert "The requirements changed (requirements.md)" in step
    assert "requirements must be approved" in step  # updating waits for the upstream approval
    client.post(f"/p/{slug}/phases/requirements/approve")
    assert f'hx-post="/p/{slug}/phases/design/update"' in client.get(f"/p/{slug}/step/design").text
