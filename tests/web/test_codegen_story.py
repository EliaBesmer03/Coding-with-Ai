"""P4 through the web app: inspect safe code proposals before accepting them."""

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from aise.phases.codegen import AddFile, CodeAgent, CodeProposalPayload, ReplaceFile
from aise.store import Author, FileChange
from aise.web.projects import ProjectRegistry
from aise.workflow import Phase, ProposalOption, new_proposal

from ..phases.codegen.conftest import todo_plan
from .conftest import make_client, make_settings

HOSTILE = '<img src=x onerror="alert(1)">'


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def registry(client: TestClient) -> ProjectRegistry:
    return client.app.state.projects  # type: ignore[attr-defined,no-any-return]


def test_code_tab_shows_every_proposed_file_without_rendering_model_html(
    tmp_path: Path,
) -> None:
    with make_client(make_settings(tmp_path)) as client:
        project = registry(client).create("Todo", "A todo app.")
        project.workflow.agents[Phase.CODE] = CodeAgent()
        source = "VALUE = 1\n"
        project.workflow.workspace.save(
            [FileChange(path="src/todo/app.py", content=source)],
            Author(kind="agent", name="code-agent"),
            "seed code",
        )
        malicious_path = f"src/todo/{HOSTILE}.py"
        payload = CodeProposalPayload(
            plan=todo_plan(),
            edits=[
                ReplaceFile(
                    path="src/todo/app.py",
                    content=f"# {HOSTILE}\nVALUE = 2\n",
                    expected_sha256=digest(source),
                ),
                AddFile(path=malicious_path, content=f"# {HOSTILE}\n"),
            ],
            design_sha256="a" * 64,
            impact=f"Review impact: {HOSTILE}",
        )
        proposal = new_proposal(
            project.workflow.workspace,
            Phase.CODE,
            "Code revision",
            [
                ProposalOption(
                    title=f"Safe title {HOSTILE}",
                    explanation=f"Safe explanation {HOSTILE}",
                    impact_text=payload.impact,
                    payload=payload.model_dump(mode="json"),
                )
            ],
        )
        project.workflow._store_proposal(Phase.CODE, proposal, "ready")

        tab = client.get("/p/todo/tabs/code")
        before = client.get("/p/todo/phases/code/proposal/0/before/src/todo/app.py")
        after = client.get("/p/todo/phases/code/proposal/0/after/src/todo/app.py")

    assert tab.status_code == 200
    assert "Proposal for code" in tab.text
    assert "Safe title" in tab.text and "Safe explanation" in tab.text
    assert "src/todo/app.py" in tab.text
    assert "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;.py" in tab.text
    assert HOSTILE not in tab.text
    assert before.headers["content-type"].startswith("text/plain")
    assert before.text == source
    assert after.headers["content-type"].startswith("text/plain")
    assert after.text == f"# {HOSTILE}\nVALUE = 2\n"
