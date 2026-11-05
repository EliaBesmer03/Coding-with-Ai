from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner, Completion, Message, ScriptedLLM
from aise.phases.codegen import CodePlan
from aise.phases.codegen.agent import CodeAgent
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.workflow import GateError, PhaseContext

from .conftest import REQUIREMENTS, todo_model, todo_plan

AUTHOR = Author(kind="agent", name="code-agent")
SECRET_DESCRIPTION = "PRIVATE INITIAL IDEA THAT MUST NEVER REACH CODE AGENTS"


def says(model: BaseModel) -> Completion:
    return Completion(
        message=Message(role="assistant", content=model.model_dump_json()), model="scripted"
    )


def context(tmp_path: Path, llm: ScriptedLLM) -> PhaseContext:
    workspace = Workspace.create(tmp_path / "todo", name="Todo", description=SECRET_DESCRIPTION)
    workspace.save_requirements(REQUIREMENTS, AUTHOR, "requirements")
    design = todo_model()
    views = render_design(design)
    workspace.save(
        [FileChange(path=DESIGN_FILE, content=model_text(design))]
        + [FileChange(path=path, content=text) for path, text in views.items()],
        AUTHOR,
        "design",
    )
    return PhaseContext(
        workspace=workspace,
        runner=AgentRunner(llm),
        adapter=PythonAdapter(),
        conversation=[],
        author=AUTHOR,
    )


def prompt(llm: ScriptedLLM, index: int = 0) -> str:
    return "\n".join(message.content or "" for message in llm.calls[index].messages)


@pytest.mark.asyncio
async def test_plan_uses_only_approved_requirements_design_and_decisions(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(todo_plan())])
    ctx = context(tmp_path, llm)

    plan = await CodeAgent()._plan(ctx)

    assert plan == todo_plan()
    sent = prompt(llm)
    assert "REQ-1" in sent and "TaskService" in sent and "D-1" in sent
    assert SECRET_DESCRIPTION not in sent
    assert llm.calls[0].role.value == "reasoning"


def invalid_plan() -> CodePlan:
    plan = todo_plan()
    domain = next(
        file for unit in plan.units for file in unit.files if file.path == "src/todo/domain.py"
    )
    domain.design_elements = []
    return plan


@pytest.mark.asyncio
async def test_plan_gets_exactly_one_semantic_retry_with_focused_feedback(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(invalid_plan()), says(todo_plan())])

    plan = await CodeAgent()._plan(context(tmp_path, llm))

    assert plan == todo_plan()
    assert len(llm.calls) == 2
    assert "class-coverage" in prompt(llm, 1)
    assert "complete corrected plan" in prompt(llm, 1)


@pytest.mark.asyncio
async def test_plan_second_semantic_failure_stops_after_two_calls(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(invalid_plan()), says(invalid_plan())])

    with pytest.raises(GateError, match="class-coverage"):
        await CodeAgent()._plan(context(tmp_path, llm))

    assert len(llm.calls) == 2


@pytest.mark.asyncio
async def test_plan_design_errors_stop_before_any_model_call(tmp_path: Path) -> None:
    llm = ScriptedLLM([])
    ctx = context(tmp_path, llm)
    design_path = ctx.workspace.root / DESIGN_FILE
    text = design_path.read_text().replace('"classes": [', '"classes": []')
    design_path.write_text(text)

    with pytest.raises(GateError, match=r"design|invalid"):
        await CodeAgent()._plan(ctx)

    assert llm.calls == []


@pytest.mark.asyncio
async def test_plan_dirty_workspace_stops_before_any_model_call(tmp_path: Path) -> None:
    llm = ScriptedLLM([])
    ctx = context(tmp_path, llm)
    (ctx.workspace.root / "README.md").write_text("hand edit\n")

    with pytest.raises(GateError, match="uncommitted"):
        await CodeAgent()._plan(ctx)

    assert llm.calls == []


@pytest.mark.asyncio
async def test_plan_existing_non_placeholder_source_stops_before_model_call(tmp_path: Path) -> None:
    llm = ScriptedLLM([])
    ctx = context(tmp_path, llm)
    ctx.workspace.save(
        [FileChange(path="src/todo/existing.py", content="VALUE = 1\n")],
        AUTHOR,
        "existing source",
    )

    with pytest.raises(GateError, match="existing source"):
        await CodeAgent()._plan(ctx)

    assert ctx.workspace.files(ArtifactKind.CODE) == ["src/todo/existing.py"]
    assert llm.calls == []


@pytest.mark.asyncio
async def test_plan_commits_no_workspace_artifact(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(todo_plan())])
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history()[0].sha

    await CodeAgent()._plan(ctx)

    assert ctx.workspace.history()[0].sha == before
    assert ctx.workspace.uncommitted_changes() == []
