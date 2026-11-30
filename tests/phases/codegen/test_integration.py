import hashlib
from pathlib import Path

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner
from aise.phases.codegen import CodeAgent, CodeRevision, ReplaceFile, RevisionDecision
from aise.phases.codegen.agent import CodeReview, GeneratedUnit
from aise.phases.codegen.checks import check_code_and_types
from aise.phases.codegen.models import GeneratedFile
from aise.phases.codegen.render import load_plan
from aise.phases.design import load_model, model_text
from aise.phases.design.model import DESIGN_FILE
from aise.phases.refinement import RefiningDesignAgent
from aise.phases.requirements import RequirementsAgent
from aise.store import Author, FileChange
from aise.web.agents import phase_agents
from aise.workflow import Phase, Status, Workflow

from ..design.test_integration import requirements_then_design
from .conftest import clean_files, todo_plan


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def generated_unit(component: str) -> GeneratedUnit:
    source = clean_files()
    unit = next(item for item in todo_plan().units if item.component == component)
    return GeneratedUnit(
        component=component,
        files=[GeneratedFile(path=item.path, content=source[item.path]) for item in unit.files],
    )


def test_normal_web_mode_registers_real_agents_for_every_phase() -> None:
    from aise.phases.deployment import DeploymentAgent

    agents, standins = phase_agents(stand_in=False)

    assert isinstance(agents[Phase.CODE], CodeAgent)
    assert isinstance(agents[Phase.DEPLOYMENT], DeploymentAgent)
    assert standins == []


def test_explicit_standin_mode_keeps_codegen_on_the_demo_agent() -> None:
    agents, standins = phase_agents(stand_in=True)

    assert not isinstance(agents[Phase.CODE], CodeAgent)
    assert Phase.CODE in standins


async def test_approved_design_generates_approvable_code_and_a_revision_realigns_stale_code(
    tmp_path: Path,
) -> None:
    service = clean_files()["src/todo/service.py"]
    revised_service = service.replace(
        "class TaskService:", 'class TaskService:\n    """Coordinate todo operations."""'
    )
    revision = RevisionDecision(
        decision=CodeRevision(
            explanation="Document the application service after the design clarification.",
            impact="Realigns the generated service with the clarified design decision.",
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
    llm = requirements_then_design(
        todo_plan(),
        generated_unit("Storage"),
        generated_unit("TodoCli"),
        CodeReview(),
        CodeReview(),
        revision,
        CodeReview(),
        CodeReview(),
    )
    workflow = Workflow.create(
        tmp_path / "workflow",
        name="Todo",
        description="A todo app.",
        agents={
            Phase.REQUIREMENTS: RequirementsAgent(),
            Phase.DESIGN: RefiningDesignAgent(),
            Phase.CODE: CodeAgent(),
        },
        runner=AgentRunner(llm),
        developer=Author(kind="developer", name="Ada"),
    )

    await workflow.start(Phase.REQUIREMENTS)
    await workflow.approve(Phase.REQUIREMENTS)
    await workflow.start(Phase.DESIGN)
    await workflow.approve(Phase.DESIGN)
    generated = await workflow.start(Phase.CODE)

    assert generated.commit is not None
    assert workflow.status().phases[Phase.CODE].status is Status.IN_REVIEW
    code_approval = await workflow.approve(Phase.CODE)
    assert code_approval.author.name == "Ada"
    assert workflow.status().phases[Phase.CODE].approved_by == "Ada"
    realisations = workflow.workspace.trace_index().realisations("REQ-1")
    assert {ref.path for ref in realisations} >= {
        "design/use-case.mmd",
        "design/class.mmd",
        "src/todo/domain.py",
        "src/todo/service.py",
    }

    changed_design = load_model(workflow.workspace)
    assert changed_design is not None
    changed_design.decisions[0].context += " The service boundary is now explicit."
    await workflow.save_edit([FileChange(path=DESIGN_FILE, content=model_text(changed_design))])
    assert workflow.status().phases[Phase.CODE].status is Status.STALE

    proposed = await workflow.revise(Phase.CODE, "Document the clarified service boundary")
    assert proposed.proposal is not None
    assert workflow.workspace.read("src/todo/service.py") == service
    await workflow.accept_proposal(Phase.CODE, 0)

    assert workflow.workspace.read("src/todo/service.py") == revised_service
    assert workflow.proposal(Phase.CODE) is None
    assert workflow.status().phases[Phase.CODE].status is Status.IN_REVIEW
    await workflow.approve(Phase.CODE)
    assert workflow.status().phases[Phase.CODE].status is Status.APPROVED


async def test_design_change_marks_code_stale_and_the_mismatch_stays_visible(
    tmp_path: Path,
) -> None:
    # Recipe-box regression: code still in review must not be approvable after the design
    # changed an operation signature the code no longer matches.
    llm = requirements_then_design(
        todo_plan(),
        generated_unit("Storage"),
        generated_unit("TodoCli"),
        CodeReview(),
        CodeReview(),
    )
    workflow = Workflow.create(
        tmp_path / "workflow",
        name="Todo",
        description="A todo app.",
        agents={
            Phase.REQUIREMENTS: RequirementsAgent(),
            Phase.DESIGN: RefiningDesignAgent(),
            Phase.CODE: CodeAgent(),
        },
        runner=AgentRunner(llm),
        developer=Author(kind="developer", name="Ada"),
    )
    await workflow.start(Phase.REQUIREMENTS)
    await workflow.approve(Phase.REQUIREMENTS)
    await workflow.start(Phase.DESIGN)
    await workflow.approve(Phase.DESIGN)
    await workflow.start(Phase.CODE)
    assert workflow.status().phases[Phase.CODE].status is Status.IN_REVIEW

    changed_design = load_model(workflow.workspace)
    assert changed_design is not None
    service = next(item for item in changed_design.classes if item.name == "TaskService")
    complete = next(item for item in service.operations if item.name == "complete")
    complete.returns = "bool"
    await workflow.save_edit([FileChange(path=DESIGN_FILE, content=model_text(changed_design))])

    code = workflow.status().phases[Phase.CODE]
    assert code.status is Status.STALE
    assert code.stale_reason is not None
    assert code.stale_reason.phase is Phase.DESIGN
    # A deviation from the design is visible, not fatal (advisory checks): the card offers
    # "Update the code" first, the mismatch is a warning, and P7 drift still reports it.
    files = {path: workflow.workspace.read(path) for path in workflow.workspace.files()}
    findings = check_code_and_types(
        load_plan(workflow.workspace),
        changed_design,
        workflow.workspace.requirements(),
        files,
        PythonAdapter().code_model(files),
    )
    signature = [item for item in findings if item.rule == "operation-signature"]
    assert signature and {item.severity for item in signature} == {"warning"}
    await workflow.approve(Phase.CODE)
    assert workflow.status().phases[Phase.CODE].status is Status.APPROVED
