"""P4 through the web app: inspect safe code proposals before accepting them."""

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from aise.phases.codegen import (
    AddFile,
    CodeAgent,
    CodeFinding,
    CodeProposalPayload,
    Dependency,
    ReplaceFile,
    render_pyproject,
    render_readme,
)
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.store import Author, FileChange
from aise.web.projects import Project, ProjectRegistry
from aise.workflow import Phase, ProposalOption, Status, new_proposal

from ..phases.codegen.conftest import REQUIREMENTS, clean_files, todo_model, todo_plan
from .conftest import make_client, make_settings

HOSTILE = '<img src=x onerror="alert(1)">'


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def registry(client: TestClient) -> ProjectRegistry:
    return client.app.state.projects  # type: ignore[attr-defined,no-any-return]


def project_with_reviewed_code(client: TestClient) -> Project:
    project = registry(client).create("Todo", "A todo app.")
    project.workflow.agents[Phase.CODE] = CodeAgent()
    workspace = project.workflow.workspace
    author = Author(kind="agent", name="code-agent")
    workspace.save_requirements(REQUIREMENTS, author, "approved requirements")
    design = todo_model()
    views = render_design(design)
    workspace.save(
        [FileChange(path=DESIGN_FILE, content=model_text(design))]
        + [FileChange(path=path, content=text) for path, text in views.items()],
        author,
        "approved design",
    )
    files = {
        **clean_files(),
        "pyproject.toml": render_pyproject(todo_plan()),
        "README.md": render_readme(todo_plan(), []),
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in sorted(files.items())],
        author,
        "reviewed code",
    )
    head = workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):
        project.workflow.state.phases[phase].status = Status.APPROVED
        project.workflow.state.phases[phase].approved_sha = head
    project.workflow.state.phases[Phase.CODE].status = Status.IN_REVIEW
    project.workflow.state.last_seen_sha = head
    return project


def store_service_proposal(project: Project) -> tuple[str, str]:
    workspace = project.workflow.workspace
    before = workspace.read("src/todo/service.py")
    after = before.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    payload = CodeProposalPayload(
        plan=todo_plan(),
        edits=[
            ReplaceFile(
                path="src/todo/service.py",
                content=after,
                expected_sha256=digest(before),
            )
        ],
        design_sha256=digest(workspace.read(DESIGN_FILE)),
        impact="Documents the approved application service.",
    )
    proposal = new_proposal(
        workspace,
        Phase.CODE,
        "Code revision",
        [
            ProposalOption(
                title="Document TaskService",
                explanation="Makes the service responsibility explicit.",
                impact_text=payload.impact,
                payload=payload.model_dump(mode="json"),
            )
        ],
    )
    project.workflow._store_proposal(Phase.CODE, proposal, "ready")
    return before, after


def test_code_tab_shows_every_proposed_file_without_rendering_model_html(
    tmp_path: Path,
) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = registry(client).create("Todo", "A todo app.")
        project.workflow.agents[Phase.CODE] = CodeAgent()
        source = "VALUE = 1\n"
        base_plan = todo_plan()
        readme = render_readme(base_plan, [])
        pyproject = render_pyproject(base_plan)
        project.workflow.workspace.save(
            [
                FileChange(path="src/todo/app.py", content=source),
                FileChange(path="README.md", content=readme),
                FileChange(path="pyproject.toml", content=pyproject),
            ],
            Author(kind="agent", name="code-agent"),
            "seed code",
        )
        malicious_path = f"src/todo/{HOSTILE}.py"
        plan = todo_plan()
        plan.dependencies = [
            Dependency(
                requirement='requests>=2; python_version < "4"',
                reason=HOSTILE,
                design_refs=["D-1"],
            )
        ]
        warning = CodeFinding(
            rule="model-warning",
            severity="warning",
            message=f"Review warning: {HOSTILE}",
        )
        payload = CodeProposalPayload(
            plan=plan,
            edits=[
                ReplaceFile(
                    path="README.md",
                    content=render_readme(plan, [warning]),
                    expected_sha256=digest(readme),
                ),
                ReplaceFile(
                    path="pyproject.toml",
                    content=render_pyproject(plan),
                    expected_sha256=digest(pyproject),
                ),
                ReplaceFile(
                    path="src/todo/app.py",
                    content=f"# {HOSTILE}\nVALUE = 2\n",
                    expected_sha256=digest(source),
                ),
                AddFile(path=malicious_path, content=f"# {HOSTILE}\n"),
            ],
            design_sha256="a" * 64,
            impact=f"Review impact: {HOSTILE}",
            findings=[warning],
        )
        proposal = new_proposal(
            project.workflow.workspace,
            Phase.CODE,
            "Code revision",
            [
                ProposalOption(
                    title=f"Safe title {HOSTILE}",
                    explanation=f"Safe explanation {HOSTILE}",
                    impact_text=f"{payload.impact}\nWarnings:\n- {warning.message}",
                    payload=payload.model_dump(mode="json"),
                )
            ],
        )
        project.workflow._store_proposal(Phase.CODE, proposal, "ready")

        tab = client.get("/p/todo/tabs/code")
        before = client.get("/p/todo/phases/code/proposal/0/before/src/todo/app.py")
        after = client.get("/p/todo/phases/code/proposal/0/after/src/todo/app.py")
        readme_after = client.get("/p/todo/phases/code/proposal/0/after/README.md")

    assert tab.status_code == 200
    assert "Proposal for code" in tab.text
    assert 'hx-trigger="sse:rail delay:50ms"' in tab.text
    assert 'hx-swap="outerHTML"' in tab.text
    assert "Safe title" in tab.text and "Safe explanation" in tab.text
    assert "Warnings:" in tab.text and "Review warning:" in tab.text
    assert "src/todo/app.py" in tab.text
    assert "README.md" in tab.text and "pyproject.toml" in tab.text
    assert "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;.py" in tab.text
    assert HOSTILE not in tab.text
    assert before.headers["content-type"].startswith("text/plain")
    assert before.text == source
    assert after.headers["content-type"].startswith("text/plain")
    assert after.text == f"# {HOSTILE}\nVALUE = 2\n"
    assert readme_after.headers["content-type"].startswith("text/plain")
    assert HOSTILE in readme_after.text


def test_developer_accepts_a_pending_code_proposal_before_approval(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = project_with_reviewed_code(client)
        _, expected = store_service_proposal(project)

        blocked_approval = client.post("/p/todo/phases/code/approve")
        accepted = client.post("/p/todo/phases/code/proposal/accept/0")
        step = client.get("/p/todo/step/code").text
        approved = client.post("/p/todo/phases/code/approve")

    assert blocked_approval.status_code == 409
    assert accepted.status_code == 200
    assert "proposal waiting" not in accepted.text
    assert "/phases/code/approve" in step
    assert project.workflow.workspace.read("src/todo/service.py") == expected
    assert project.workflow.proposal(Phase.CODE) is None
    assert approved.status_code == 200
    assert project.workflow.status().phases[Phase.CODE].status is Status.APPROVED


def test_developer_discards_a_code_proposal_without_changing_code(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = project_with_reviewed_code(client)
        before, _ = store_service_proposal(project)

        discarded = client.post("/p/todo/phases/code/proposal/discard")
        missing_discard = client.post("/p/todo/phases/code/proposal/discard")
        missing_accept = client.post("/p/todo/phases/code/proposal/accept/0")

    assert discarded.status_code == 200
    assert project.workflow.workspace.read("src/todo/service.py") == before
    assert project.workflow.proposal(Phase.CODE) is None
    assert project.workflow.status().phases[Phase.CODE].status is Status.IN_REVIEW
    assert missing_discard.status_code == 409
    assert missing_accept.status_code == 409


def test_generated_files_and_requirement_design_code_trace_are_navigable(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project_with_reviewed_code(client)

        code_tab = client.get("/p/todo/tabs/code").text
        requirement_trace = client.get("/p/todo/trace/REQ-1").text
        class_trace = client.get("/p/todo/trace/class:Task").text

    assert "src/todo/domain.py" in code_tab
    assert "src/todo/service.py" in code_tab
    positions = [
        requirement_trace.index(text)
        for text in ("use-case:UC-1", "class:Task", "src/todo/domain.py")
    ]
    assert positions == sorted(positions)
    assert 'hx-get="/p/todo/edit/src/todo/domain.py"' in requirement_trace
    assert "src/todo/domain.py" in class_trace
