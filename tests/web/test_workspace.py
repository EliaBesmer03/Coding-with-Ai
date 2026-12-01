"""The project screen: one page per phase, its conversation and the one composer."""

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


def scripted(tmp_path: Path, script: list[Completion]) -> Iterator[TestClient]:
    with make_client(make_settings(tmp_path, llm=ScriptedLLM(script))) as client:
        yield client


def create(client: TestClient) -> str:
    response = client.post("/projects", data={"name": "Todo", "description": "x"})
    return str(response.headers["location"]).removeprefix("/p/")


def registry(client: TestClient) -> ProjectRegistry:
    projects: ProjectRegistry = client.app.state.projects  # type: ignore[attr-defined]
    return projects


def wait(client: TestClient, slug: str) -> None:
    client.portal.call(registry(client).get(slug).wait)  # type: ignore[union-attr]


def approve(client: TestClient, slug: str, *phases: str) -> None:
    for phase in phases:
        client.post(f"/p/{slug}/phases/{phase}/start")
        wait(client, slug)
        client.post(f"/p/{slug}/phases/{phase}/approve")


# --- page and focus ----------------------------------------------------------------------


def test_the_project_opens_on_the_overview_with_the_next_step(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")

    page = client.get(f"/p/{slug}").text

    assert 'data-page="overview"' in page
    assert 'class="tile status-approved"' in page and 'class="tile status-not_started"' in page
    assert "Ready to start: the design" in page  # first phase that is not approved
    assert f'hx-post="/p/{slug}/phases/design/start"' in page
    assert f'href="/p/{slug}?phase=design"' in page
    assert "Project conversation" in page


def test_the_tiles_show_one_key_number_per_phase(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements", "design")

    tiles = client.get(f"/p/{slug}/tiles").text

    assert "requirement" in tiles and "diagrams" in tiles


def test_every_page_has_a_pipeline_a_next_step_and_a_conversation(client: TestClient) -> None:
    slug = create(client)

    for page in ("requirements", "design", "code", "tests", "deployment", "maintenance", "history"):
        response = client.get(f"/p/{slug}?phase={page}")
        assert response.status_code == 200, page
        assert 'class="pipeline timeline"' in response.text
        assert 'id="conversation-log"' in response.text
    assert client.get(f"/p/{slug}?phase=marketing").status_code == 404


def test_a_blocked_phase_says_why(client: TestClient) -> None:
    slug = create(client)

    step = client.get(f"/p/{slug}/step/code").text

    assert "Code cannot start yet" in step
    assert "must be approved" in step


# --- composer: ask, change, answer -------------------------------------------------------


def test_ask_changes_nothing_and_shows_question_and_answer(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")
    before = registry(client).get(slug).workflow.status().phases[Phase.REQUIREMENTS].status

    response = client.post(
        f"/p/{slug}/conversation/requirements",
        data={"mode": "ask", "message": "Why is REQ-1 a must?", "refs": "REQ-1"},
    )
    wait(client, slug)
    log = client.get(f"/p/{slug}/conversation/requirements").text
    after = registry(client).get(slug).workflow.status().phases[Phase.REQUIREMENTS].status

    assert response.status_code == 202
    assert "[focus: REQ-1] Why is REQ-1 a must?" in log
    assert before is after is Status.APPROVED


def test_change_revises_the_phase(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")

    client.post(
        f"/p/{slug}/conversation/requirements",
        data={"mode": "change", "message": "Tasks need a due date"},
    )
    wait(client, slug)
    state = registry(client).get(slug).workflow.status().phases[Phase.REQUIREMENTS]

    assert state.status is Status.IN_REVIEW
    assert "Tasks need a due date" in client.get(f"/p/{slug}/conversation/requirements").text


def test_invalid_references_are_dropped(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")

    client.post(
        f"/p/{slug}/conversation/requirements",
        data={"mode": "ask", "message": "Hi", "refs": ["REQ-1", "<script>", "class:Task"]},
    )
    wait(client, slug)
    log = client.get(f"/p/{slug}/conversation/requirements").text

    assert "[focus: REQ-1, class:Task] Hi" in log
    assert "<script>" not in log


def test_empty_messages_and_unknown_modes_are_refused(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")
    url = f"/p/{slug}/conversation/requirements"

    assert client.post(url, data={"mode": "ask", "message": "  "}).status_code == 400
    assert client.post(url, data={"mode": "shout", "message": "x"}).status_code == 400
    assert client.post(url, data={"mode": "answer", "answers": "x"}).status_code == 409


def test_a_phase_that_has_not_started_offers_no_composer(client: TestClient) -> None:
    slug = create(client)

    composer = client.get(f"/p/{slug}/composer/requirements").text

    assert "data-composer" not in composer
    assert "Start this phase first" in composer


# --- project conversation (orchestrator, changes) -----------------------------------------


def test_the_project_conversation_uses_the_orchestrator(tmp_path: Path) -> None:
    script = [
        calls("change_phase", phase="requirements", instruction="Tasks get a due date"),
        says("I asked the requirements agent; design is now stale."),
    ]
    for client in scripted(tmp_path, script):
        slug = create(client)
        approve(client, slug, "requirements", "design")

        response = client.post(
            f"/p/{slug}/conversation/project",
            data={"mode": "ask", "message": "Tasks need a due date"},
        )
        pending = response.text
        wait(client, slug)
        log = client.get(f"/p/{slug}/conversation/maintenance").text
        design = registry(client).get(slug).workflow.status().phases[Phase.DESIGN].status

    assert response.status_code == 202
    assert "Tasks need a due date" in pending
    assert "I asked the requirements agent; design is now stale." in log
    assert design is Status.STALE


def test_orchestrator_failure_is_readable(tmp_path: Path) -> None:
    for client in scripted(tmp_path, []):  # exhausted script = failing model
        slug = create(client)
        client.post(f"/p/{slug}/conversation/project", data={"mode": "ask", "message": "Hello?"})
        wait(client, slug)

        log = client.get(f"/p/{slug}/conversation/project").text
        start = client.post(f"/p/{slug}/phases/requirements/start")

    assert "orchestrator failed" in log
    assert "Traceback" not in log
    assert start.status_code == 202


def test_conversation_text_is_escaped(tmp_path: Path) -> None:
    for client in scripted(tmp_path, [says("<img src=x onerror=alert(1)>")]):
        slug = create(client)
        client.post(
            f"/p/{slug}/conversation/project",
            data={"mode": "ask", "message": "<script>alert(2)</script>"},
        )
        wait(client, slug)

        log = client.get(f"/p/{slug}/conversation/project").text

    assert "<script>alert(2)</script>" not in log
    assert "<img src=x" not in log
    assert "&lt;img src=x onerror=alert(1)&gt;" in log


def test_the_project_composer_offers_a_new_change(client: TestClient) -> None:
    slug = create(client)

    composer = client.get(f"/p/{slug}/composer/maintenance").text

    assert 'value="ask"' in composer and 'value="change"' in composer
    assert "Start a change" in composer


# --- retry and update ----------------------------------------------------------------------


def test_retry_without_an_earlier_request_generates_again(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")
    client.post(f"/p/{slug}/phases/design/start")
    wait(client, slug)

    response = client.post(f"/p/{slug}/phases/design/retry")
    wait(client, slug)
    entries = registry(client).get(slug).workflow.conversations.entries(Phase.DESIGN)

    assert response.status_code == 202
    assert [e.content for e in entries if e.role == "user"] == [
        "Generate the design again from the approved inputs."
    ]


def test_retry_repeats_the_last_request(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements")
    client.post(f"/p/{slug}/phases/requirements/revise", data={"instruction": "Add due dates"})
    wait(client, slug)

    response = client.post(f"/p/{slug}/phases/requirements/retry")
    wait(client, slug)
    entries = registry(client).get(slug).workflow.conversations.entries(Phase.REQUIREMENTS)

    assert response.status_code == 202
    assert [e.content for e in entries if e.role == "user"][-2:] == ["Add due dates"] * 2


def test_update_brings_a_stale_phase_back_into_review(client: TestClient) -> None:
    slug = create(client)
    approve(client, slug, "requirements", "design")
    client.post(f"/p/{slug}/phases/requirements/revise", data={"instruction": "Add due dates"})
    wait(client, slug)
    client.post(f"/p/{slug}/phases/requirements/approve")

    response = client.post(f"/p/{slug}/phases/design/update")
    wait(client, slug)
    state = registry(client).get(slug).workflow.status().phases[Phase.DESIGN]
    entries = registry(client).get(slug).workflow.conversations.entries(Phase.DESIGN)

    assert response.status_code == 202
    assert state.status is Status.IN_REVIEW
    assert (
        "follows the approved change in the requirements (requirements.md)" in entries[-2].content
    )


def test_the_progress_card_names_the_running_operation(client: TestClient) -> None:
    slug = create(client)
    project = registry(client).get(slug)
    project.operation_label = "Working on your change (design)"
    project.operation_started = None

    class Running:
        def done(self) -> bool:
            return False

    project.operation = Running()  # type: ignore[assignment]
    log = client.get(f"/p/{slug}/conversation/design").text
    project.operation = None

    assert "Working on your change (design)" in log
    assert 'class="spinner"' in log


def test_the_end_of_a_run_is_announced_once_the_project_is_idle(client: TestClient) -> None:
    """Found in the habit-tracker walkthrough: the conversation kept its running timer after the
    phase was in review. The last phase event arrives while the operation still counts as
    running, so a refresh then still showed the progress card and nothing refreshed later."""
    slug = create(client)
    project = registry(client).get(slug)
    seen: list[tuple[object, bool]] = []
    original = project.publish

    def recording(item: object) -> None:
        seen.append((item, project.busy()))
        original(item)  # type: ignore[arg-type]

    project.publish = recording  # type: ignore[method-assign]
    client.post(f"/p/{slug}/phases/requirements/start")
    wait(client, slug)

    assert seen[-1] == ("rail", False)
    assert 'class="progress-card"' not in client.get(f"/p/{slug}/conversation/requirements").text


def test_fix_repairs_the_problems_the_design_reported(client: TestClient) -> None:
    from aise.phases.design.model import DESIGN_FILE
    from aise.store import Author, FileChange

    from ..phases.design.conftest import todo_model

    slug = create(client)
    approve(client, slug, "requirements")
    client.post(f"/p/{slug}/phases/design/start")
    wait(client, slug)
    workflow = registry(client).get(slug).workflow
    model = todo_model()
    model.components[1].depends_on = [model.components[0].name]  # Storage -> TodoCli -> Storage
    workflow.workspace.save(
        [FileChange(path=DESIGN_FILE, content=model.model_dump_json(indent=2))],
        Author(kind="developer", name="dev"),
        "a design with a component cycle",
    )

    step = client.get(f"/p/{slug}/step/design").text
    response = client.post(f"/p/{slug}/phases/design/fix")
    wait(client, slug)
    request = [e.content for e in workflow.conversations.entries(Phase.DESIGN) if e.role == "user"]

    assert "Let aise fix them" in step and "component-cycle" in step
    assert response.status_code == 202
    assert "component-cycle" in request[-1] and "Fix exactly these problems" in request[-1]


def test_code_problems_left_after_generation_get_the_one_click_fix(tmp_path: Path) -> None:
    """Found in the habit-tracker walkthrough: leftover P4 errors used to discard the run; now
    the code is kept and the Next step card offers to fix exactly those problems."""
    from aise.web.routes.workspace import blocking_problems

    for client in scripted(tmp_path, []):
        slug = create(client)
        approve(client, slug, "requirements", "design")
        project = registry(client).get(slug)
        client.post(f"/p/{slug}/phases/code/start")
        wait(client, slug)
        problems = ["placeholder (src/app/task.py): incomplete implementation marker at line 3"]
        import aise.web.routes.workspace as module

        original = module._code_problems
        module._code_problems = lambda _project, found=problems: found  # type: ignore[assignment]
        try:
            step = client.get(f"/p/{slug}/step/code").text
            assert blocking_problems(project, Phase.CODE) == problems
        finally:
            module._code_problems = original  # type: ignore[assignment]

    assert "must be fixed before approval" in step
    assert f'hx-post="/p/{slug}/phases/code/fix"' in step


def test_pseudo_questions_offer_no_answer_mode(client: TestClient) -> None:
    """Found in the habit-tracker walkthrough: P5's 'Review the persisted run evidence' made
    the composer default to Answer, and a code fix went to the tests phase as an answer."""
    from aise.web.routes.workspace import conversation_context

    slug = create(client)
    project = registry(client).get(slug)
    state = project.workflow.state.phases[Phase.REQUIREMENTS]
    state.status = Status.NEEDS_INPUT
    state.questions = ["Review the persisted run evidence before deciding the next correction."]

    context = conversation_context(project, "requirements")

    assert "answer" not in context["modes"] and context["questions"] == []


def test_a_code_request_that_needs_the_design_first_is_one_click_away(
    client: TestClient,
) -> None:
    """Found in the habit-tracker walkthrough: the code agent explained which design change
    the joker feature needed, but the card offered Approve and the change step counted as done.
    Now the card says so and sends the explanation to the design phase in one click; the later
    code update repeats the deferred request."""
    slug = create(client)
    approve(client, slug, "requirements", "design", "code")
    workflow = registry(client).get(slug).workflow
    workflow.conversations.append(Phase.CODE, "user", "Add a weekly joker", author="dev")
    workflow.conversations.append(
        Phase.CODE,
        "assistant",
        "No code proposal: the approved design must change first at class:Task. "
        "Task.longest_streak() needs a today parameter.",
        author="code-agent",
    )

    step = client.get(f"/p/{slug}/step/code").text
    response = client.post(f"/p/{slug}/phases/code/design-first")
    wait(client, slug)
    design_request = next(
        e.content
        for e in reversed(workflow.conversations.entries(Phase.DESIGN))
        if e.role == "user"
    )

    assert "The design must change first" in step and "needs a today parameter" in step
    assert f'hx-post="/p/{slug}/phases/code/design-first"' in step
    assert "/phases/code/approve" not in step
    assert response.status_code == 202
    assert "Request: Add a weekly joker" in design_request
    assert "needs a today parameter" in design_request


def test_after_the_design_change_the_code_update_repeats_the_deferred_request(
    client: TestClient,
) -> None:
    slug = create(client)
    approve(client, slug, "requirements", "design", "code")
    workflow = registry(client).get(slug).workflow
    workflow.conversations.append(Phase.CODE, "user", "Add a weekly joker", author="dev")
    workflow.conversations.append(
        Phase.CODE,
        "assistant",
        "No code proposal: the approved design must change first at class:Task. Needs today.",
        author="code-agent",
    )
    client.post(f"/p/{slug}/phases/code/design-first")
    wait(client, slug)
    client.post(f"/p/{slug}/phases/design/approve")

    step = client.get(f"/p/{slug}/step/code").text
    client.post(f"/p/{slug}/phases/code/update")
    wait(client, slug)
    request = [e.content for e in workflow.conversations.entries(Phase.CODE) if e.role == "user"]

    assert f'hx-post="/p/{slug}/phases/code/update"' in step
    assert request[-1].startswith("Add a weekly joker")
    assert "design has been changed to support this" in request[-1]


def test_try_again_never_replays_an_accept_as_a_change_request(client: TestClient) -> None:
    """Found in the tic-tac-toe walkthrough: 'Try again' sent 'Accept proposal: ...' to the
    test agent as an instruction. It repeats the last real request instead."""
    slug = create(client)
    approve(client, slug, "requirements")
    workflow = registry(client).get(slug).workflow
    workflow.conversations.append(Phase.REQUIREMENTS, "user", "Add a due date", author="dev")
    workflow.conversations.append(
        Phase.REQUIREMENTS, "user", "Accept proposal: Add a due date", author="dev"
    )

    client.post(f"/p/{slug}/phases/requirements/retry")
    wait(client, slug)
    requests = [
        e.content for e in workflow.conversations.entries(Phase.REQUIREMENTS) if e.role == "user"
    ]

    assert requests[-1] == "Add a due date"
