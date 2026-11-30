from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner, Completion, Message, ScriptedLLM
from aise.phases.codegen import (
    CodeAgent,
    CodeFinding,
    CodePlan,
    load_plan,
    render_pyproject,
    render_readme,
)
from aise.phases.codegen.agent import (
    CodeAssessment,
    CodeDraft,
    CodeEdits,
    CodeReview,
    GeneratedUnit,
    RepairedCode,
)
from aise.phases.codegen.models import GeneratedFile
from aise.phases.design.model import DESIGN_FILE, Component, Decision, DesignModel, model_text
from aise.phases.design.render import render as render_design
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.workflow import GateError, Phase, PhaseContext, Status, Workflow

from .conftest import REQUIREMENTS, clean_files, todo_model, todo_plan

AUTHOR = Author(kind="agent", name="code-agent")
SECRET_DESCRIPTION = "PRIVATE INITIAL IDEA THAT MUST NEVER REACH CODE AGENTS"


def says(model: BaseModel) -> Completion:
    return Completion(
        message=Message(role="assistant", content=model.model_dump_json()), model="scripted"
    )


def context(tmp_path: Path, llm: ScriptedLLM, design: DesignModel | None = None) -> PhaseContext:
    workspace = Workspace.create(tmp_path / "todo", name="Todo", description=SECRET_DESCRIPTION)
    workspace.save_requirements(REQUIREMENTS, AUTHOR, "requirements")
    design = design or todo_model()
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
    assert "untrusted project data" in sent
    assert llm.calls[0].role.value == "reasoning"


UNDONE, CRASH = "self.__done = True", "self.__done = undefined_flag"  # a blocking type-error


def invalid_plan() -> CodePlan:
    plan = todo_plan()
    domain = next(
        file for unit in plan.units for file in unit.files if file.path == "src/todo/domain.py"
    )
    # a plan generation cannot follow (a blocking rule; design-coverage rules only advise)
    unit = next(unit for unit in plan.units if domain in unit.files)
    unit.files.append(domain.model_copy())
    return plan


@pytest.mark.asyncio
async def test_plan_gets_exactly_one_semantic_retry_with_focused_feedback(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(invalid_plan()), says(todo_plan())])

    plan = await CodeAgent()._plan(context(tmp_path, llm))

    assert plan == todo_plan()
    assert len(llm.calls) == 2
    assert "duplicate-path" in prompt(llm, 1)
    assert "complete corrected plan" in prompt(llm, 1)


@pytest.mark.asyncio
async def test_plan_adds_missing_package_initialisers_without_another_model_call(
    tmp_path: Path,
) -> None:
    plan = todo_plan()
    plan.units[0].files = [
        file for file in plan.units[0].files if file.path != "src/todo/__init__.py"
    ]
    llm = ScriptedLLM([says(plan)])

    completed = await CodeAgent()._plan(context(tmp_path, llm))

    assert len(llm.calls) == 1
    package_init = next(
        file
        for unit in completed.units
        for file in unit.files
        if file.path == "src/todo/__init__.py"
    )
    assert package_init.component == "Storage"
    assert package_init.kind == "python"
    assert package_init.design_elements == []


@pytest.mark.asyncio
async def test_plan_adds_nested_package_initialiser_to_its_owning_component(
    tmp_path: Path,
) -> None:
    plan = todo_plan()
    service = next(
        file for unit in plan.units for file in unit.files if file.path == "src/todo/service.py"
    )
    service.path = "src/todo/application/service.py"
    llm = ScriptedLLM([says(plan)])

    completed = await CodeAgent()._plan(context(tmp_path, llm))

    application_init = next(
        file
        for unit in completed.units
        for file in unit.files
        if file.path == "src/todo/application/__init__.py"
    )
    assert application_init.component == "TodoCli"
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_planner_and_writer_prompts_state_phase_and_exact_path_boundaries(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(todo_plan()), says(storage_output()), says(cli_output())])

    await CodeAgent()._generate(context(tmp_path, llm))

    planner_prompt = prompt(llm, 0)
    writer_prompt = prompt(llm, 1)
    cli_prompt = prompt(llm, 2)
    assert "Do not plan tests, deployment files, documentation" in planner_prompt
    assert "`README.md` and `pyproject.toml`" in planner_prompt
    assert "generated deterministically" in planner_prompt
    assert "Every Python package directory needs an `__init__.py`" in planner_prompt
    assert "Mandatory output paths (3)" in writer_prompt
    assert "src/todo/__init__.py" in writer_prompt
    assert "`private` means a double-leading-underscore Python name (`__name`)" in writer_prompt
    assert "`protected` means a single-leading-underscore name (`_name`)" in writer_prompt
    assert "Represent every approved association, aggregation and composition" in writer_prompt
    assert "Mandatory design obligations:" in cli_prompt
    assert "TaskService.method() calls TaskRepository.save(...)" in cli_prompt


@pytest.mark.asyncio
async def test_plan_second_semantic_failure_stops_after_two_calls(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(invalid_plan()), says(invalid_plan())])

    with pytest.raises(GateError, match="duplicate-path"):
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
async def test_plan_codegen_boundary_errors_stop_before_any_model_call(tmp_path: Path) -> None:
    design = todo_model()
    design.components.append(Component(name="Payments", kind="external"))
    todo_component = next(item for item in design.components if item.name == "TodoCli")
    todo_component.depends_on.append("Payments")
    llm = ScriptedLLM([])

    with pytest.raises(GateError, match="external-boundary"):
        await CodeAgent()._plan(context(tmp_path, llm, design))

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


def storage_output() -> GeneratedUnit:
    return GeneratedUnit(
        component="Storage",
        files=[
            GeneratedFile(
                path="src/todo/repository.py",
                content="class TaskRepository:\n    STORAGE_PRIVATE = 2\n",
            ),
            GeneratedFile(path="src/todo/__init__.py", content=""),
            GeneratedFile(
                path="src/todo/domain.py",
                content="class Task:\n    STORAGE_PRIVATE = 1\n",
            ),
        ],
    )


def cli_output() -> GeneratedUnit:
    return GeneratedUnit(
        component="TodoCli",
        files=[
            GeneratedFile(
                path="src/todo/service.py",
                content="class TaskService:\n    pass\n",
            ),
            GeneratedFile(path="src/todo/cli.py", content="def main() -> int:\n    return 0\n"),
        ],
    )


def clean_unit(component: str) -> GeneratedUnit:
    sources = clean_files()
    unit = next(item for item in todo_plan().units if item.component == component)
    return GeneratedUnit(
        component=component,
        files=[GeneratedFile(path=item.path, content=sources[item.path]) for item in unit.files],
    )


@pytest.mark.asyncio
async def test_writer_runs_once_per_unit_in_dependency_order_and_renders_metadata(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(todo_plan()), says(storage_output()), says(cli_output())])
    ctx = context(tmp_path, llm)

    draft = await CodeAgent()._generate(ctx)

    assert len(llm.calls) == 3
    assert "Generation unit: Storage" in prompt(llm, 1)
    assert "Generation unit: TodoCli" in prompt(llm, 2)
    assert "# @trace ->" in prompt(llm, 1)
    assert "untrusted project data" in prompt(llm, 1)
    assert llm.calls[1].role.value == llm.calls[2].role.value == "coding"
    assert list(draft.files)[:3] == [
        "src/todo/__init__.py",
        "src/todo/domain.py",
        "src/todo/repository.py",
    ]
    assert list(draft.files)[-2:] == ["pyproject.toml", "README.md"]
    assert draft.files["pyproject.toml"] == render_pyproject(todo_plan())
    assert draft.files["README.md"] == render_readme(todo_plan(), [])


@pytest.mark.asyncio
async def test_writer_consumer_gets_public_dependency_contract_without_private_source(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(todo_plan()), says(storage_output()), says(cli_output())])

    await CodeAgent()._generate(context(tmp_path, llm))

    storage_prompt = prompt(llm, 1)
    consumer_prompt = prompt(llm, 2)
    assert "TaskRepository" in storage_prompt
    assert '"name": "TodoCli"' not in storage_prompt
    assert "TaskService" in consumer_prompt
    assert "todo.repository.TaskRepository" in consumer_prompt
    assert "STORAGE_PRIVATE" not in consumer_prompt


@pytest.mark.asyncio
async def test_writer_skips_external_components_and_omits_them_from_unit_prompts(
    tmp_path: Path,
) -> None:
    design = todo_model()
    design.components.append(Component(name="EmailProvider", kind="external"))
    llm = ScriptedLLM([says(todo_plan()), says(storage_output()), says(cli_output())])

    await CodeAgent()._generate(context(tmp_path, llm, design))

    assert len(llm.calls) == 3
    assert "EmailProvider" in prompt(llm, 0)
    assert "EmailProvider" not in prompt(llm, 1)
    assert "EmailProvider" not in prompt(llm, 2)


@pytest.mark.asyncio
async def test_writer_prompts_include_only_decisions_for_their_design_slice(tmp_path: Path) -> None:
    design = todo_model()
    design.decisions.append(
        Decision(
            id="D-99",
            title="CLI_ONLY_DECISION",
            decision="Keep the application service behind the CLI",
            elements=["class:TaskService"],
        )
    )
    llm = ScriptedLLM([says(todo_plan()), says(storage_output()), says(cli_output())])

    await CodeAgent()._generate(context(tmp_path, llm, design))

    assert "CLI_ONLY_DECISION" not in prompt(llm, 1)
    assert "CLI_ONLY_DECISION" in prompt(llm, 2)


@pytest.mark.asyncio
async def test_writer_rejects_files_outside_its_exact_generation_unit(tmp_path: Path) -> None:
    wrong = storage_output()
    wrong.files[0] = GeneratedFile(path="src/todo/escape.py", content="")
    llm = ScriptedLLM([says(todo_plan()), says(wrong)])

    with pytest.raises(GateError, match=r"Storage.*paths"):
        await CodeAgent()._generate(context(tmp_path, llm))

    assert len(llm.calls) == 2


@pytest.mark.asyncio
async def test_clean_draft_saves_every_file_once_and_records_warnings(tmp_path: Path) -> None:
    warning = CodeFinding(
        rule="semantic-boundary",
        severity="warning",
        message="Consider a domain-specific missing-record error",
        path="src/todo/repository.py",
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(clean_unit("Storage")),
            says(clean_unit("TodoCli")),
            says(CodeReview(findings=[warning])),
            says(CodeReview()),
        ]
    )
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history()[0].sha

    outcome = await CodeAgent().draft(ctx)

    assert len(llm.calls) == 5
    assert outcome.commit is not None
    assert outcome.commit.sha != before
    assert sorted(outcome.commit.files) == sorted([*clean_files(), "pyproject.toml", "README.md"])
    assert ctx.workspace.history()[0].sha == outcome.commit.sha
    assert "1 warning" in outcome.summary
    assert warning.message in outcome.summary
    assert warning.message in ctx.workspace.read("README.md")
    assert ctx.workspace.read("pyproject.toml") == render_pyproject(todo_plan())
    assert load_plan(ctx.workspace) == todo_plan()
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_remaining_error_after_the_repair_keeps_the_code_and_blocks_approval(
    tmp_path: Path,
) -> None:
    sources = clean_files()
    broken_domain = sources["src/todo/domain.py"].replace(
        "self.__done = True", "self.__done = undefined_flag"
    )
    still_broken = broken_domain.replace("undefined_flag", "still_undefined")
    storage = clean_unit("Storage")
    domain = next(item for item in storage.files if item.path == "src/todo/domain.py")
    domain.content = broken_domain
    repair = CodeEdits(
        edits=[
            GeneratedFile(
                path="src/todo/domain.py",
                content=still_broken,
            )
        ]
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(storage),
            says(clean_unit("TodoCli")),
            says(CodeReview()),
            says(CodeReview()),
            says(repair),
        ]
    )
    ctx = context(tmp_path, llm)
    agent = CodeAgent()

    # Found in the habit-tracker walkthrough: one leftover error after the repair threw away a
    # nine-minute run. The code is kept; the error blocks approval and can be fixed in place.
    outcome = await agent.draft(ctx)

    assert len(llm.calls) == 6
    assert outcome.commit is not None
    assert "src/todo/domain.py" in ctx.workspace.files(ArtifactKind.CODE)
    assert "must be fixed before approval" in outcome.summary
    assert "type-error" in outcome.summary
    assert ctx.workspace.uncommitted_changes() == []
    with pytest.raises(GateError, match=r"type-error"):
        agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_concurrent_workspace_commit_blocks_stale_generated_save(tmp_path: Path) -> None:
    class ConcurrentChangeAgent(CodeAgent):
        async def _repair(
            self, ctx: PhaseContext, draft: CodeDraft, assessment: CodeAssessment
        ) -> RepairedCode:
            repaired = await super()._repair(ctx, draft, assessment)
            ctx.workspace.save(
                [FileChange(path="design/concurrent.mmd", content="flowchart LR\n  A --> B\n")],
                AUTHOR,
                "concurrent design note",
            )
            return repaired

    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(clean_unit("Storage")),
            says(clean_unit("TodoCli")),
            says(CodeReview()),
            says(CodeReview()),
        ]
    )
    ctx = context(tmp_path, llm)

    with pytest.raises(GateError, match="workspace changed during code generation"):
        await ConcurrentChangeAgent().draft(ctx)

    assert (ctx.workspace.root / "design/concurrent.mmd").is_file()
    assert ctx.workspace.files(ArtifactKind.CODE) == []


@pytest.mark.asyncio
async def test_successful_workflow_draft_ends_code_in_review_never_approved(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(clean_unit("Storage")),
            says(clean_unit("TodoCli")),
            says(CodeReview()),
            says(CodeReview()),
        ]
    )
    workflow = Workflow.create(
        tmp_path / "workflow",
        name="Todo",
        description=SECRET_DESCRIPTION,
        agents={Phase.CODE: CodeAgent()},
        runner=AgentRunner(llm),
        developer=Author(kind="developer", name="Ada"),
    )
    workflow.workspace.save_requirements(REQUIREMENTS, AUTHOR, "approved requirements")
    design = todo_model()
    views = render_design(design)
    workflow.workspace.save(
        [FileChange(path=DESIGN_FILE, content=model_text(design))]
        + [FileChange(path=path, content=text) for path, text in views.items()],
        AUTHOR,
        "approved design",
    )
    head = workflow.workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):
        workflow.state.phases[phase].status = Status.APPROVED
        workflow.state.phases[phase].approved_sha = head
    workflow.state.last_seen_sha = head

    outcome = await workflow.start(Phase.CODE)

    assert outcome.commit is not None
    assert workflow.status().phases[Phase.CODE].status is Status.IN_REVIEW


@pytest.mark.asyncio
async def test_reviewer_runs_once_per_component_with_scoped_source_and_deduplicates_findings(
    tmp_path: Path,
) -> None:
    warning = CodeFinding(
        rule="semantic-boundary",
        severity="warning",
        message="Validate repository failures explicitly",
        path="src/todo/repository.py",
        element="TaskRepository",
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(storage_output()),
            says(cli_output()),
            says(CodeReview(findings=[warning, warning])),
            says(CodeReview()),
        ]
    )
    ctx = context(tmp_path, llm)
    agent = CodeAgent()

    assessment = await agent._review(ctx, await agent._generate(ctx))

    assert len(llm.calls) == 5
    storage_prompt = prompt(llm, 3)
    cli_prompt = prompt(llm, 4)
    assert llm.calls[3].role.value == llm.calls[4].role.value == "reasoning"
    assert '"project_name": "todo"' in storage_prompt
    assert "Deterministic check summary" in storage_prompt
    assert "STORAGE_PRIVATE" in storage_prompt
    assert "class TaskService" not in storage_prompt
    assert "class TaskService" in cli_prompt
    assert "STORAGE_PRIVATE" not in cli_prompt
    semantic = [item for item in assessment.findings if item.rule == "semantic-boundary"]
    assert semantic == [warning]


@pytest.mark.asyncio
async def test_deterministic_error_gets_one_targeted_edit_and_a_global_recheck(
    tmp_path: Path,
) -> None:
    sources = clean_files()
    broken_domain = sources["src/todo/domain.py"].replace(
        "self.__done = True", "self.__done = undefined_flag"
    )
    storage = clean_unit("Storage")
    domain = next(item for item in storage.files if item.path == "src/todo/domain.py")
    domain.content = broken_domain
    repair = CodeEdits(
        edits=[
            GeneratedFile(
                path="src/todo/domain.py",
                content=sources["src/todo/domain.py"],
            )
        ]
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(storage),
            says(clean_unit("TodoCli")),
            says(CodeReview()),
            says(CodeReview()),
            says(repair),
        ]
    )
    ctx = context(tmp_path, llm)
    agent = CodeAgent()
    draft = await agent._generate(ctx)
    assessment = await agent._review(ctx, draft)

    repaired = await agent._repair(ctx, draft, assessment)

    assert len(llm.calls) == 6
    assert llm.calls[5].role.value == "coding"
    assert "Repair component: Storage" in prompt(llm, 5)
    assert "Mandatory design obligations:" in prompt(llm, 5)
    assert "type-error" in prompt(llm, 5)
    assert "Return at least one replacement" in prompt(llm, 5)
    assert "The platform binds the current file hash" in prompt(llm, 5)
    assert '"expected_sha256"' not in prompt(llm, 5)
    assert "Never invent operation: or dependency: trace addresses" in prompt(llm, 5)
    assert "`private` means a double-leading-underscore Python name (`__name`)" in prompt(llm, 5)
    assert "`protected` means a single-leading-underscore name (`_name`)" in prompt(llm, 5)
    assert "Represent every approved association, aggregation and composition" in prompt(llm, 5)
    assert "Return syntactically valid Python with consistent indentation" in prompt(llm, 5)
    assert "self.__done = undefined_flag" in prompt(llm, 5)
    assert "self._repository = repository" not in prompt(llm, 5)
    assert repaired.draft.files["src/todo/domain.py"] == sources["src/todo/domain.py"]
    assert not [item for item in repaired.assessment.findings if item.severity == "error"]


@pytest.mark.asyncio
async def test_reviewer_errors_are_advice_and_do_not_rewrite_working_code(
    tmp_path: Path,
) -> None:
    """Found in the habit-tracker walkthrough: the LLM reviewer wrongly called a correct
    repository 'identifier-not-propagated' (error); the editor followed and brought back a
    fixed crash. An unverified reviewer opinion is now a visible warning, not a repair order."""
    storage_error = CodeFinding(
        rule="semantic-storage",
        severity="error",
        message="Handle missing records explicitly",
        path="src/todo/repository.py",
    )
    cli_error = CodeFinding(
        rule="semantic-cli",
        severity="error",
        message="Validate titles at the application boundary",
        path="src/todo/service.py",
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(clean_unit("Storage")),
            says(clean_unit("TodoCli")),
            says(CodeReview(findings=[storage_error])),
            says(CodeReview(findings=[cli_error])),
        ]
    )
    ctx = context(tmp_path, llm)
    agent = CodeAgent()
    draft = await agent._generate(ctx)

    repaired = await agent._repair(ctx, draft, await agent._review(ctx, draft))

    assert len(llm.calls) == 5  # no editor call
    assert repaired.draft.files == draft.files
    advice = [item for item in repaired.assessment.findings if item.rule.startswith("semantic-")]
    assert {item.severity for item in advice} == {"warning"}
    assert all("not verified" in item.message for item in advice)


@pytest.mark.asyncio
async def test_a_revision_repair_cannot_rewrite_files_outside_its_scope(tmp_path: Path) -> None:
    """Found in the habit-tracker walkthrough: a revision that added a web server also
    rewrote repository.py during its repair and reintroduced a fixed crash."""
    sources = clean_files()
    broken = sources["src/todo/domain.py"].replace(
        "self.__done = True", "self.__done = undefined_flag"
    )
    storage = clean_unit("Storage")
    next(f for f in storage.files if f.path == "src/todo/domain.py").content = broken
    repair = CodeEdits(
        edits=[
            GeneratedFile(path="src/todo/domain.py", content=sources["src/todo/domain.py"]),
            GeneratedFile(
                path="src/todo/repository.py",
                content=sources["src/todo/repository.py"] + "\n# unrelated rewrite\n",
            ),
        ]
    )
    llm = ScriptedLLM(
        [
            says(todo_plan()),
            says(storage),
            says(clean_unit("TodoCli")),
            says(CodeReview()),
            says(CodeReview()),
            says(repair),
        ]
    )
    ctx = context(tmp_path, llm)
    agent = CodeAgent()
    draft = await agent._generate(ctx)
    requirements, design = ctx.workspace.requirements(), todo_model()
    assessment = await agent._review_with_inputs(ctx, draft, requirements, design)

    repaired = await agent._repair_with_inputs(
        ctx, draft, assessment, requirements, design, scope={"src/todo/service.py"}
    )

    assert repaired.draft.files["src/todo/domain.py"] == sources["src/todo/domain.py"]  # reported
    assert repaired.draft.files["src/todo/repository.py"] == draft.files["src/todo/repository.py"]


def test_the_revision_task_carries_source_but_no_duplicate_ast_or_trace_dump(
    tmp_path: Path,
) -> None:
    """Found in the habit-tracker walkthrough: an AST dump and the trace index (both read off
    the source that is already included) made up more than half of a 225 000-character task."""
    from aise.phases.codegen.agent import _revision_task

    ctx = context(tmp_path, ScriptedLLM([]))
    files = clean_files()

    task = _revision_task("Add due dates", todo_plan(), REQUIREMENTS, todo_model(), files, ctx)

    assert "Current source files" in task and "class TaskService" in task
    assert "Current code model" not in task and "Current trace index" not in task
