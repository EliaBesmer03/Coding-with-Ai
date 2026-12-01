import hashlib
from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner, Completion, Message, ScriptedLLM
from aise.phases.codegen import (
    AddFile,
    CodeAgent,
    CodeProposalPayload,
    CodeRevision,
    DeleteFile,
    Dependency,
    DesignRevisionRequired,
    GeneratedFile,
    ReplaceFile,
    RevisionDecision,
    load_plan,
    render_pyproject,
    render_readme,
)
from aise.phases.codegen.agent import CodeEdits, CodeReview
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.store import Author, FileChange, Workspace
from aise.workflow import GateError, Phase, PhaseContext, Proposal, ProposalOption, new_proposal

from .conftest import REQUIREMENTS, clean_files, todo_model, todo_plan

AUTHOR = Author(kind="agent", name="code-agent")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def says(model: BaseModel) -> Completion:
    return Completion(
        message=Message(role="assistant", content=model.model_dump_json()), model="scripted"
    )


def answers(text: str) -> Completion:
    return Completion(message=Message(role="assistant", content=text), model="scripted")


def prompt(llm: ScriptedLLM, index: int = 0) -> str:
    return "\n".join(message.content or "" for message in llm.calls[index].messages)


def context(tmp_path: Path, llm: ScriptedLLM | None = None) -> PhaseContext:
    workspace = Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")
    workspace.save_requirements(REQUIREMENTS, AUTHOR, "requirements")
    design = todo_model()
    views = render_design(design)
    workspace.save(
        [FileChange(path=DESIGN_FILE, content=model_text(design))]
        + [FileChange(path=path, content=text) for path, text in views.items()],
        AUTHOR,
        "design",
    )
    files = {
        **clean_files(),
        "pyproject.toml": render_pyproject(todo_plan()),
        "README.md": render_readme(todo_plan(), []),
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in sorted(files.items())],
        AUTHOR,
        "code",
    )
    return PhaseContext(
        workspace=workspace,
        runner=AgentRunner(llm or ScriptedLLM([])),
        adapter=PythonAdapter(),
        conversation=[],
        author=AUTHOR,
    )


def code_proposal(
    ctx: PhaseContext,
    edits: list[AddFile | ReplaceFile | DeleteFile],
    *,
    design_sha256: str | None = None,
) -> Proposal:
    payload = CodeProposalPayload(
        plan=todo_plan(),
        edits=edits,
        design_sha256=design_sha256 or digest(ctx.workspace.read(DESIGN_FILE)),
        impact="Updates the generated implementation.",
        findings=[],
    )
    return new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Code revision",
        [
            ProposalOption(
                title="Revise code",
                explanation="Prepared revision",
                impact_text=payload.impact,
                payload=payload.model_dump(mode="json"),
            )
        ],
    )


def test_preview_lists_every_hash_guarded_file_change(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    readme = ctx.workspace.read("README.md")
    pyproject = ctx.workspace.read("pyproject.toml")
    cli = ctx.workspace.read("src/todo/cli.py")
    payload = CodeProposalPayload(
        plan=todo_plan(),
        edits=[
            AddFile(path="src/todo/new.py", content="VALUE = 1\n"),
            ReplaceFile(path="README.md", content="# Revised\n", expected_sha256=digest(readme)),
            ReplaceFile(
                path="pyproject.toml",
                content=pyproject + "# revised\n",
                expected_sha256=digest(pyproject),
            ),
            DeleteFile(path="src/todo/cli.py", expected_sha256=digest(cli)),
        ],
        design_sha256="a" * 64,
        impact="Adds a module and updates metadata.",
        findings=[],
    )
    proposal = new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Code revision",
        [
            ProposalOption(
                title="Revise code",
                explanation="Prepared revision",
                impact_text=payload.impact,
                payload=payload.model_dump(mode="json"),
            )
        ],
    )

    previews = CodeAgent().preview(ctx.workspace, proposal, 0)

    assert [path for path, _, _ in previews] == [
        "README.md",
        "pyproject.toml",
        "src/todo/cli.py",
        "src/todo/new.py",
    ]
    assert previews[0] == ("README.md", readme, "# Revised\n")
    assert previews[2] == ("src/todo/cli.py", cli, "")
    assert previews[3] == ("src/todo/new.py", "", "VALUE = 1\n")


def test_preview_returns_empty_for_invalid_or_stale_payload(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    readme = ctx.workspace.read("README.md")
    invalid = new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Invalid",
        [ProposalOption(title="Invalid", payload={"edits": []})],
    )
    stale_payload = CodeProposalPayload(
        plan=todo_plan(),
        edits=[
            ReplaceFile(path="README.md", content="# Revised\n", expected_sha256=digest("stale"))
        ],
        design_sha256="a" * 64,
        impact="Updates documentation.",
        findings=[],
    )
    stale = new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Stale",
        [
            ProposalOption(
                title="Stale",
                payload=stale_payload.model_dump(mode="json"),
            )
        ],
    )
    existing = ctx.workspace.read("src/todo/service.py")
    strict_payload = CodeProposalPayload(
        plan=todo_plan(),
        edits=[
            AddFile(path="src/todo/service.py", content=existing),
            ReplaceFile(path="README.md", content="# Revised\n", expected_sha256=digest(readme)),
        ],
        design_sha256="a" * 64,
        impact="Must not ignore a violated expected-absent precondition.",
        findings=[],
    )
    violated_absence = new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Violated absence",
        [
            ProposalOption(
                title="Violated absence",
                payload=strict_payload.model_dump(mode="json"),
            )
        ],
    )

    assert readme
    assert CodeAgent().preview(ctx.workspace, invalid, 0) == []
    assert CodeAgent().preview(ctx.workspace, stale, 0) == []
    assert CodeAgent().preview(ctx.workspace, violated_absence, 0) == []


@pytest.mark.asyncio
async def test_revise_creates_validated_proposal_without_changing_workspace(
    tmp_path: Path,
) -> None:
    service = clean_files()["src/todo/service.py"]
    revised_service = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    decision = RevisionDecision(
        decision=CodeRevision(
            explanation="Document the application service responsibility.",
            impact="Clarifies the approved service without changing behaviour.",
            plan=todo_plan(),
            edits=[
                ReplaceFile(
                    path="src/todo/service.py",
                    content=revised_service,
                    expected_sha256=digest(service),
                )
            ],
        )
    )
    llm = ScriptedLLM([says(decision), says(CodeReview()), says(CodeReview())])
    ctx = context(tmp_path, llm)
    before_sha = ctx.workspace.history(limit=1)[0].sha
    before_files = {
        path: ctx.workspace.read(path)
        for path in ctx.workspace.files()
        if path.startswith("src/") or path in {"README.md", "pyproject.toml"}
    }

    outcome = await CodeAgent().revise(ctx, "Document TaskService")

    assert outcome.proposal is not None
    assert outcome.commit is None
    assert ctx.workspace.history(limit=1)[0].sha == before_sha
    assert {path: ctx.workspace.read(path) for path in before_files} == before_files
    assert ctx.workspace.uncommitted_changes() == []
    assert len(llm.calls) == 3
    option = outcome.proposal.options[0]
    payload = CodeProposalPayload.model_validate(option.payload)
    assert payload.plan == todo_plan()
    assert payload.impact == decision.decision.impact
    assert payload.design_sha256 == digest(ctx.workspace.read(DESIGN_FILE))
    assert [edit.path for edit in payload.edits] == ["src/todo/service.py"]
    assert payload.findings == []
    assert CodeAgent().preview(ctx.workspace, outcome.proposal, 0)[0] == (
        "src/todo/service.py",
        service,
        revised_service,
    )


@pytest.mark.asyncio
async def test_revision_task_supplies_the_exact_hash_of_every_editable_file(
    tmp_path: Path,
) -> None:
    # Recipe-box regression: without the hashes in the task the model invented all-zero
    # expected_sha256 values and every revision failed with a hash conflict.
    decision = RevisionDecision(
        decision=DesignRevisionRequired(
            blocking_ref="class:TaskService", explanation="Needs a design change first."
        )
    )
    llm = ScriptedLLM([says(decision)])
    ctx = context(tmp_path, llm)

    await CodeAgent().revise(ctx, "Change TaskService")

    task = prompt(llm)
    editable = [
        path
        for path in ctx.workspace.files()
        if path.startswith("src/") or path in {"README.md", "pyproject.toml"}
    ]
    assert editable
    for path in editable:
        assert f'"{path}": "{digest(ctx.workspace.read(path))}"' in task


@pytest.mark.asyncio
async def test_design_contradiction_creates_no_proposal_and_names_blocking_element(
    tmp_path: Path,
) -> None:
    decision = RevisionDecision(
        decision=DesignRevisionRequired(
            explanation="Task would no longer have identity.",
            blocking_ref="class:Task",
        )
    )
    llm = ScriptedLLM([says(decision)])
    ctx = context(tmp_path, llm)
    before_sha = ctx.workspace.history(limit=1)[0].sha

    outcome = await CodeAgent().revise(ctx, "Replace Task with a string")

    assert outcome.proposal is None
    assert outcome.commit is None
    assert "class:Task" in outcome.summary
    assert "Task would no longer have identity" in outcome.summary
    assert ctx.workspace.history(limit=1)[0].sha == before_sha
    assert ctx.workspace.uncommitted_changes() == []
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_revision_model_cannot_write_generated_metadata_directly(tmp_path: Path) -> None:
    readme = render_readme(todo_plan(), [])
    decision = RevisionDecision(
        decision=CodeRevision(
            explanation="Replace generated documentation.",
            impact="Changes generated metadata.",
            plan=todo_plan(),
            edits=[
                ReplaceFile(
                    path="README.md",
                    content="# model-authored\n",
                    expected_sha256=digest(readme),
                )
            ],
        )
    )
    llm = ScriptedLLM([says(decision)])
    ctx = context(tmp_path, llm)
    before_sha = ctx.workspace.history(limit=1)[0].sha

    outcome = await CodeAgent().revise(ctx, "Rewrite README")

    # the model edit is dropped, not fatal: aise renders both files from the plan
    assert outcome.proposal is None and "No code change" in outcome.summary
    assert ctx.workspace.history(limit=1)[0].sha == before_sha
    assert ctx.workspace.read("README.md") == readme
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_revision_errors_receive_one_targeted_repair_before_proposal(
    tmp_path: Path,
) -> None:
    service = clean_files()["src/todo/service.py"]
    broken = service.replace("task.complete()", "task.complete_now()")  # crashes: blocks
    repaired = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    decision = RevisionDecision(
        decision=CodeRevision(
            explanation="Clarify service responsibility.",
            impact="Documents the service while preserving behaviour.",
            plan=todo_plan(),
            edits=[
                ReplaceFile(
                    path="src/todo/service.py",
                    content=broken,
                    expected_sha256=digest(service),
                )
            ],
        )
    )
    repair = CodeEdits(
        edits=[
            GeneratedFile(
                path="src/todo/service.py",
                content=repaired,
            )
        ]
    )
    llm = ScriptedLLM([says(decision), says(CodeReview()), says(CodeReview()), says(repair)])
    ctx = context(tmp_path, llm)

    outcome = await CodeAgent().revise(ctx, "Document TaskService")

    assert outcome.proposal is not None
    payload = CodeProposalPayload.model_validate(outcome.proposal.options[0].payload)
    assert len(payload.edits) == 1
    assert isinstance(payload.edits[0], ReplaceFile)
    assert payload.edits[0].content == repaired
    assert len(llm.calls) == 4
    assert "Repair component: TodoCli" in prompt(llm, 3)


@pytest.mark.asyncio
async def test_plan_only_revision_renders_toml_and_readme_deterministically(
    tmp_path: Path,
) -> None:
    plan = todo_plan()
    plan.dependencies = [
        Dependency(
            requirement="rich>=13",
            reason="Readable command-line output",
            design_refs=["component:TodoCli"],
        )
    ]
    decision = RevisionDecision(
        decision=CodeRevision(
            explanation="Add the approved CLI presentation dependency.",
            impact="Adds one runtime dependency and documents it.",
            plan=plan,
            edits=[],
        )
    )
    llm = ScriptedLLM([says(decision), says(CodeReview()), says(CodeReview())])
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    outcome = await CodeAgent().revise(ctx, "Use Rich for CLI output")

    assert outcome.proposal is not None
    payload = CodeProposalPayload.model_validate(outcome.proposal.options[0].payload)
    assert [edit.path for edit in payload.edits] == ["README.md", "pyproject.toml"]
    rendered = {
        path: after for path, _, after in CodeAgent().preview(ctx.workspace, outcome.proposal, 0)
    }
    assert rendered["pyproject.toml"] == render_pyproject(plan)
    assert rendered["README.md"] == render_readme(plan, [])
    assert ctx.workspace.history(limit=1)[0].sha == before

    accepted = await CodeAgent().accept(ctx, outcome.proposal, 0)

    assert accepted.commit is not None
    assert accepted.commit.files == ["README.md", "pyproject.toml"]
    assert load_plan(ctx.workspace) == plan


@pytest.mark.asyncio
async def test_accept_rechecks_and_commits_valid_edits_once(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    service = ctx.workspace.read("src/todo/service.py")
    revised = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    proposal = code_proposal(
        ctx,
        [
            ReplaceFile(
                path="src/todo/service.py",
                content=revised,
                expected_sha256=digest(service),
            )
        ],
    )
    before = ctx.workspace.history(limit=1)[0].sha

    outcome = await CodeAgent().accept(ctx, proposal, 0)

    assert outcome.commit is not None
    assert outcome.commit.sha != before
    assert outcome.commit.files == ["src/todo/service.py"]
    assert ctx.workspace.read("src/todo/service.py") == revised
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_accept_refuses_changed_source_and_preserves_the_newer_file(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    service = ctx.workspace.read("src/todo/service.py")
    proposal = code_proposal(
        ctx,
        [
            ReplaceFile(
                path="src/todo/service.py",
                content=service + "# proposed\n",
                expected_sha256=digest(service),
            )
        ],
    )
    newer = service + "# developer change\n"
    newer_commit = ctx.workspace.save(
        [FileChange(path="src/todo/service.py", content=newer)], AUTHOR, "developer edit"
    )

    with pytest.raises(GateError, match=r"hash conflict|no longer applies"):
        await CodeAgent().accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == newer_commit.sha
    assert ctx.workspace.read("src/todo/service.py") == newer


@pytest.mark.asyncio
async def test_accept_refuses_changed_design_before_touching_code(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    service = ctx.workspace.read("src/todo/service.py")
    proposal = code_proposal(
        ctx,
        [
            ReplaceFile(
                path="src/todo/service.py",
                content=service + "# proposed\n",
                expected_sha256=digest(service),
            )
        ],
    )
    design = todo_model()
    design.classes[0].description = "A newly clarified task entity"
    views = render_design(design)
    design_commit = ctx.workspace.save(
        [FileChange(path=DESIGN_FILE, content=model_text(design))]
        + [FileChange(path=path, content=text) for path, text in views.items()],
        AUTHOR,
        "clarify design",
    )

    with pytest.raises(GateError, match=r"design.*changed"):
        await CodeAgent().accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == design_commit.sha
    assert ctx.workspace.read("src/todo/service.py") == service


@pytest.mark.asyncio
async def test_accept_refuses_unsafe_or_invalid_payload_without_writes(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    before = ctx.workspace.history(limit=1)[0].sha
    proposal = new_proposal(
        ctx.workspace,
        Phase.CODE,
        "Unsafe",
        [
            ProposalOption(
                title="Unsafe",
                payload={
                    "plan": todo_plan().model_dump(mode="json"),
                    "edits": [
                        {
                            "op": "add",
                            "path": "../escape.py",
                            "content": "bad\n",
                            "expected_absent": True,
                        }
                    ],
                    "design_sha256": digest(ctx.workspace.read(DESIGN_FILE)),
                    "impact": "Escape the workspace.",
                    "findings": [],
                },
            )
        ],
    )

    with pytest.raises(GateError, match="invalid proposal payload"):
        await CodeAgent().accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert not (ctx.workspace.root.parent / "escape.py").exists()


@pytest.mark.asyncio
async def test_accept_refuses_new_error_findings_and_preserves_files(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    service = ctx.workspace.read("src/todo/service.py")
    proposal = code_proposal(
        ctx,
        [
            ReplaceFile(
                path="src/todo/service.py",
                content="pass\n",
                expected_sha256=digest(service),
            )
        ],
    )
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(GateError, match=r"invalid|placeholder|missing"):
        await CodeAgent().accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert ctx.workspace.read("src/todo/service.py") == service


@pytest.mark.asyncio
async def test_discuss_uses_approved_context_and_relevant_source_without_writes(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([answers("REQ-2 is implemented by TaskService.complete.")])
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    reply = await CodeAgent().discuss(ctx, "Where does TaskService implement REQ-2?")

    sent = prompt(llm)
    assert reply == "REQ-2 is implemented by TaskService.complete."
    assert "REQ-2" in sent
    assert "D-1" in sent
    assert "TaskService" in sent
    assert "src/todo/service.py" in sent
    assert "def complete" in sent
    assert "TaskService(TaskRepository())" not in sent
    assert ctx.workspace.history(limit=1)[0].sha == before
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_a_revision_too_long_for_one_answer_is_written_file_by_file(
    tmp_path: Path,
) -> None:
    """Found in the tic-tac-toe walkthrough: a change touching many files made the editor's
    single answer (plan plus every complete file) longer than the model can return; it was
    cut off at about 23 000 characters three times. aise then asks for an outline and writes
    each file in a call of its own, binding the file hashes itself."""
    from aise.phases.codegen.models import RevisionOutline, RevisionOutlineFile

    service = clean_files()["src/todo/service.py"]
    documented = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    truncated = answers('{"decision":{"kind":"code","explanation":"Document the serv')
    outline = RevisionOutline(
        explanation="Document TaskService.",
        impact="Docstring only.",
        plan=todo_plan(),
        files=[
            RevisionOutlineFile(
                path="src/todo/service.py", op="replace", change="Add a class docstring."
            )
        ],
    )
    llm = ScriptedLLM(
        [
            truncated,
            truncated,
            truncated,
            says(outline),
            says(GeneratedFile(path="src/todo/service.py", content=documented)),
            says(CodeReview()),
            says(CodeReview()),
        ]
    )
    ctx = context(tmp_path, llm)

    outcome = await CodeAgent().revise(ctx, "Document TaskService")

    assert outcome.proposal is not None
    payload = CodeProposalPayload.model_validate(outcome.proposal.options[0].payload)
    [edit] = payload.edits
    assert isinstance(edit, ReplaceFile)
    assert edit.content == documented
    assert edit.expected_sha256 == digest(service)  # bound by aise, not by the model
    assert "Return only the outline" in prompt(llm, 3)
    assert "src/todo/service.py" in prompt(llm, 4) and "Add a class docstring." in prompt(llm, 4)


@pytest.mark.asyncio
async def test_a_copied_hash_slip_no_longer_discards_a_revision(tmp_path: Path) -> None:
    """Audit after the tic-tac-toe walkthrough: the editor copies each file's hash from the task;
    one wrong digit discarded the whole revision. aise binds the hash of the file the revision
    was asked about; the proposal keeps it, so Accept still refuses a file changed meanwhile."""
    service = clean_files()["src/todo/service.py"]
    documented = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    decision = RevisionDecision(
        decision=CodeRevision(
            explanation="Document TaskService.",
            impact="Docstring only.",
            plan=todo_plan(),
            edits=[
                ReplaceFile(
                    path="src/todo/service.py", content=documented, expected_sha256="0" * 64
                )
            ],
        )
    )
    llm = ScriptedLLM([says(decision), says(CodeReview()), says(CodeReview())])
    ctx = context(tmp_path, llm)

    outcome = await CodeAgent().revise(ctx, "Document TaskService")

    assert outcome.proposal is not None
    payload = CodeProposalPayload.model_validate(outcome.proposal.options[0].payload)
    [edit] = payload.edits
    assert isinstance(edit, ReplaceFile) and edit.expected_sha256 == digest(service)
