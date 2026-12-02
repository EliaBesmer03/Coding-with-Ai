import hashlib
from pathlib import Path

import pytest
from pydantic import BaseModel

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner, Completion, Message, ScriptedLLM
from aise.phases.codegen import render_pyproject, render_readme
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.phases.testing import TestAgent
from aise.phases.testing.agent import (
    GeneratedTestFile,
    TestDraft,
    TestEdit,
    TestPlanningOutput,
    TestReview,
    TestScenarioDraft,
)
from aise.phases.testing.models import TestFinding
from aise.store import Author, FileChange, Workspace
from aise.workflow import Phase, PhaseContext, PhaseState, Status

from ..codegen.conftest import REQUIREMENTS, clean_files, todo_plan
from ..design.conftest import todo_model

AUTHOR = Author(kind="agent", name="test-agent")
DEVELOPER = Author(kind="developer", name="Eli")
SECRET_DESCRIPTION = "PRIVATE INITIAL IDEA THAT MUST NEVER REACH TEST AGENTS"


def says(model: BaseModel) -> Completion:
    return Completion(
        message=Message(role="assistant", content=model.model_dump_json()),
        model="scripted",
    )


def scenario_drafts() -> list[TestScenarioDraft]:
    return [
        TestScenarioDraft(
            title="Complete a task",
            level="integration",
            automated=True,
            requirements=["REQ-2"],
            acceptance=[{"requirement_id": "REQ-2", "criterion": 1}],
            use_cases=["UC-2"],
            design_refs=["sequence:complete-task", "class:TaskService"],
            code_targets=[{"path": "src/todo/service.py", "element": "TaskService.complete"}],
            arrange=["A stored incomplete task"],
            action="Complete the task.",
            oracle={
                "kind": "state",
                "expected": "The selected task is complete.",
                "sources": [{"kind": "artifact", "ref": "REQ-2"}],
            },
            target_file="tests/integration/test_service.py",
            test_name="test_complete_task",
        ),
        TestScenarioDraft(
            title="Respond within one second",
            level="system",
            automated=True,
            requirements=["NFR-1"],
            acceptance=[{"requirement_id": "NFR-1", "criterion": 1}],
            code_targets=[{"path": "src/todo/service.py", "element": "TaskService.add"}],
            arrange=["A deterministic clock fixture"],
            action="Measure adding one task.",
            oracle={
                "kind": "property",
                "expected": "The operation finishes within one second.",
                "sources": [{"kind": "artifact", "ref": "NFR-1"}],
            },
            target_file="tests/system/test_performance.py",
            test_name="test_response_time",
        ),
        TestScenarioDraft(
            title="Add a task",
            level="unit",
            automated=True,
            requirements=["REQ-1"],
            acceptance=[{"requirement_id": "REQ-1", "criterion": 1}],
            use_cases=["UC-1"],
            design_refs=["sequence:add-task", "class:TaskService"],
            code_targets=[{"path": "src/todo/service.py", "element": "TaskService.add"}],
            arrange=["An empty repository"],
            action="Add a task.",
            oracle={
                "kind": "state",
                "expected": "The task is returned and stored.",
                "sources": [{"kind": "artifact", "ref": "REQ-1"}],
            },
            target_file="tests/unit/test_service.py",
            test_name="test_add_task",
        ),
    ]


def planning_output() -> TestPlanningOutput:
    return TestPlanningOutput(scenarios=scenario_drafts())


def generated_files() -> list[GeneratedTestFile]:
    return [
        GeneratedTestFile(
            path="tests/unit/test_service.py",
            content="""\
from todo.repository import TaskRepository
from todo.service import TaskService

# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService
def test_add_task() -> None:
    repository = TaskRepository()
    task = TaskService(repository).add("Buy milk")
    assert task.title == "Buy milk"
    assert repository.get(task.id) == task
""",
        ),
        GeneratedTestFile(
            path="tests/integration/test_service.py",
            content="""\
from todo.repository import TaskRepository
from todo.service import TaskService

# @trace -> REQ-2, UC-2, sequence:complete-task, class:TaskService
def test_complete_task() -> None:
    service = TaskService(TaskRepository())
    task = service.add("Buy milk")
    service.complete(task.id)
    assert task.title == "Buy milk"
""",
        ),
        GeneratedTestFile(
            path="tests/system/test_performance.py",
            content="""\
# @trace -> NFR-1
def test_response_time(service, clock) -> None:
    clock.start()
    service.add("Buy milk")
    assert clock.elapsed() < 1.0
""",
        ),
    ]


def clean_reviews() -> list[TestReview]:
    return [TestReview() for _ in generated_files()]


def context(tmp_path: Path, llm: ScriptedLLM) -> PhaseContext:
    workspace = Workspace.create(tmp_path / "todo", name="Todo", description=SECRET_DESCRIPTION)
    workspace.save_requirements(REQUIREMENTS, AUTHOR, "requirements")
    design = todo_model()
    views = render_design(design)
    plan = todo_plan()
    files = {
        **clean_files(),
        "pyproject.toml": render_pyproject(plan),
        "README.md": render_readme(plan, []),
        DESIGN_FILE: model_text(design),
        **views,
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in sorted(files.items())],
        AUTHOR,
        "approved code",
    )
    return PhaseContext(
        workspace=workspace,
        runner=AgentRunner(llm),
        adapter=PythonAdapter(),
        conversation=[],
        conversation_entries=[],
        author=AUTHOR,
        developer=DEVELOPER,
        phases={Phase.CODE: PhaseState(status=Status.APPROVED)},
    )


def prompt(llm: ScriptedLLM, index: int) -> str:
    return "\n".join(message.content or "" for message in llm.calls[index].messages)


async def reviewed_candidate(agent: TestAgent, ctx: PhaseContext) -> TestDraft:
    generated = await agent._generate(ctx)
    return await agent._review_and_repair(ctx, generated)


@pytest.mark.asyncio
async def test_plan_prompt_uses_approved_contracts_without_private_description(
    tmp_path: Path,
) -> None:
    scripts = [says(planning_output()), *(says(item) for item in generated_files())]
    llm = ScriptedLLM(scripts)
    ctx = context(tmp_path, llm)

    draft = await TestAgent()._generate(ctx)

    sent = prompt(llm, 0)
    assert draft.ready
    assert "REQ-1" in sent and "TaskService" in sent and "CodePlan" in sent
    assert "Input fingerprints" in sent and "Approved test inventory" in sent
    assert "Oracle source contract" in sent
    assert "non-empty `arrange` list" in sent
    assert "CodeModel:src/pkg/module.py:function" in sent
    assert "code_targets" in sent
    assert "Forbidden private product APIs across the approved code" in sent
    assert "TaskService._repository" in sent
    assert SECRET_DESCRIPTION not in sent
    assert llm.calls[0].role.value == "reasoning"


@pytest.mark.asyncio
async def test_writer_receives_exact_required_trace_tags(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(planning_output()), *(says(item) for item in generated_files())])

    await TestAgent()._generate(context(tmp_path, llm))

    unit_prompt = prompt(llm, 1)
    assert "Exact required trace tag for every test definition in this file" in unit_prompt
    assert (
        "test_add_task: # @trace -> REQ-1, UC-1, class:TaskService, sequence:add-task"
        in unit_prompt
    )


@pytest.mark.asyncio
async def test_writer_and_editor_receive_exact_forbidden_private_product_apis(
    tmp_path: Path,
) -> None:
    generated = generated_files()
    reviews = clean_reviews()
    reviews[0] = TestReview(
        findings=[
            TestFinding(
                rule="private-api",
                severity="error",
                message="Generated test must use only public product APIs.",
                scenario_id="TST-1",
                path=generated[0].path,
            )
        ]
    )
    edit = TestEdit(
        path=generated[0].path,
        expected_sha256=hashlib.sha256(generated[0].content.encode()).hexdigest(),
        content=generated[0].content + "\n# Repaired without private access.\n",
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in reviews),
            says(edit),
        ]
    )

    await reviewed_candidate(TestAgent(), context(tmp_path, llm))

    writer_prompt = prompt(llm, 1)
    editor_prompt = prompt(llm, 7)
    for forbidden in ["TaskService._repository"]:
        assert forbidden in writer_prompt
        assert forbidden in editor_prompt
    assert "TaskRepository._tasks" not in writer_prompt
    assert "never reference these in tests" in writer_prompt
    assert "use the approved public operation instead" in editor_prompt


@pytest.mark.asyncio
async def test_writer_and_editor_name_every_time_call_rejected_by_static_checks(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(planning_output()), *(says(item) for item in generated_files())])

    await TestAgent()._generate(context(tmp_path, llm))

    writer_prompt = prompt(llm, 1)
    for forbidden in ["time.time", "time.monotonic", "time.perf_counter"]:
        assert forbidden in writer_prompt
    assert "deterministic `clock` fixture" in writer_prompt

    edit_prompt = (Path(__file__).parents[3] / "src/aise/prompts/testing/edit.md").read_text()
    for forbidden in ["time.time", "time.monotonic", "time.perf_counter"]:
        assert forbidden in edit_prompt


def test_planner_prompt_requires_test_paths_under_tests() -> None:
    prompt_text = (Path(__file__).parents[3] / "src/aise/prompts/testing/plan.md").read_text()

    assert "`target_file` is always a relative path under `tests/`" in prompt_text
    assert "never a product source path" in prompt_text


def test_planner_prompt_requires_deterministic_clock_for_timing_scenarios() -> None:
    prompt_text = (Path(__file__).parents[3] / "src/aise/prompts/testing/plan.md").read_text()

    assert "For timing, latency or timeout scenarios" in prompt_text
    for forbidden in ["time.monotonic", "time.time", "time.perf_counter", "datetime.now"]:
        assert forbidden in prompt_text
    assert "A clock fixture must return controlled values" in prompt_text


@pytest.mark.asyncio
async def test_invalid_plan_gets_one_correction_round(tmp_path: Path) -> None:
    missing_arrange = scenario_drafts()
    missing_arrange[0].arrange = []
    scripts = [
        says(TestPlanningOutput(scenarios=missing_arrange)),
        says(planning_output()),
        *(says(item) for item in generated_files()),
    ]
    llm = ScriptedLLM(scripts)

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert draft.ready
    correction = prompt(llm, 1)
    assert "missing-arrange" in correction
    assert "Your previous test planning answer" in correction
    assert llm.calls[1].role.value == "reasoning"


@pytest.mark.asyncio
async def test_plan_findings_stop_after_one_correction_round(tmp_path: Path) -> None:
    missing_arrange = scenario_drafts()
    missing_arrange[0].arrange = []
    scripts = [
        says(TestPlanningOutput(scenarios=missing_arrange)),
        says(TestPlanningOutput(scenarios=missing_arrange)),
    ]
    llm = ScriptedLLM(scripts)

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert not draft.ready
    assert {item.rule for item in draft.findings} == {"missing-arrange"}
    assert len(llm.calls) == 2


@pytest.mark.asyncio
async def test_writer_calls_follow_level_order_and_receive_only_relevant_source(
    tmp_path: Path,
) -> None:
    scripts = [says(planning_output()), *(says(item) for item in generated_files())]
    llm = ScriptedLLM(scripts)

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert list(draft.files) == [
        "tests/unit/test_service.py",
        "tests/integration/test_service.py",
        "tests/system/test_performance.py",
    ]
    writer_prompts = [prompt(llm, index) for index in range(1, 4)]
    assert [
        name in task
        for name, task in zip(
            ["test_add_task", "test_complete_task", "test_response_time"],
            writer_prompts,
            strict=True,
        )
    ] == [True, True, True]
    assert all("src/todo/service.py" in task for task in writer_prompts)
    # other modules appear only as a public surface (names and signatures), never as source
    assert all("self.__done = True" not in task for task in writer_prompts)
    assert all("class Task:" in task or "class Task(" in task for task in writer_prompts)
    assert '"name": "complete-task"' not in writer_prompts[0]
    assert '"name": "add-task"' not in writer_prompts[1]
    assert all(call.role.value == "coding" for call in llm.calls[1:])


@pytest.mark.asyncio
async def test_draft_keeps_workspace_unchanged_and_exposes_validated_candidate(
    tmp_path: Path,
) -> None:
    scripts = [
        says(planning_output()),
        *(says(item) for item in generated_files()),
        *(says(item) for item in clean_reviews()),
    ]
    llm = ScriptedLLM(scripts)
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    agent = TestAgent()
    candidate = await reviewed_candidate(agent, ctx)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert candidate.ready
    assert len(candidate.files) == 3


@pytest.mark.asyncio
async def test_reviewers_return_findings_only_with_exact_per_file_call_budget(
    tmp_path: Path,
) -> None:
    scripts = [
        says(planning_output()),
        *(says(item) for item in generated_files()),
        *(says(item) for item in clean_reviews()),
    ]
    llm = ScriptedLLM(scripts)

    agent = TestAgent()
    candidate = await reviewed_candidate(agent, context(tmp_path, llm))

    assert candidate.ready
    assert [call.role.value for call in llm.calls] == [
        "reasoning",
        "coding",
        "coding",
        "coding",
        "reasoning",
        "reasoning",
        "reasoning",
    ]
    assert all("Return findings only" in prompt(llm, index) for index in range(4, 7))


@pytest.mark.asyncio
async def test_one_erroneous_file_receives_exactly_one_hash_guarded_editor_call(
    tmp_path: Path,
) -> None:
    generated = generated_files()
    original = generated[0]
    repaired_source = original.content + "\n# Reviewed oracle remains requirement-backed.\n"
    reviews = clean_reviews()
    reviews[0] = TestReview(
        findings=[
            TestFinding(
                rule="review-oracle",
                severity="error",
                message="Strengthen the observable result.",
                scenario_id="TST-1",
                path=original.path,
            )
        ]
    )
    edit = TestEdit(
        path=original.path,
        expected_sha256=hashlib.sha256(original.content.encode()).hexdigest(),
        content=repaired_source,
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in reviews),
            says(edit),
        ]
    )
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    agent = TestAgent()
    candidate = await reviewed_candidate(agent, ctx)

    assert len(llm.calls) == 8
    assert llm.calls[-1].role.value == "coding"
    assert candidate.files[original.path] == repaired_source
    assert candidate.plan is not None
    managed = next(item for item in candidate.plan.managed_files if item.path == original.path)
    assert managed.sha256 == hashlib.sha256(repaired_source.encode()).hexdigest()
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_editor_hash_of_the_in_memory_candidate_is_bound_by_aise(
    tmp_path: Path,
) -> None:
    generated = generated_files()
    reviews = clean_reviews()
    reviews[0] = TestReview(
        findings=[
            TestFinding(
                rule="review-oracle",
                severity="error",
                message="Strengthen the observable result.",
                scenario_id="TST-1",
                path=generated[0].path,
            )
        ]
    )
    stale_edit = TestEdit(
        path=generated[0].path,
        expected_sha256="0" * 64,
        content=generated[0].content + "\n# stale edit\n",
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in reviews),
            says(stale_edit),
        ]
    )
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    agent = TestAgent()
    candidate = await reviewed_candidate(agent, ctx)

    # the candidate only lives in aise's memory: aise binds the hash itself instead of
    # discarding a whole draft over a copied number (tic-tac-toe walkthrough audit)
    assert len(llm.calls) == 8
    assert candidate.files[generated[0].path].endswith("# stale edit\n")
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_remaining_static_error_stops_after_one_editor_and_preserves_head(
    tmp_path: Path,
) -> None:
    generated = generated_files()
    generated[0] = generated[0].model_copy(
        update={
            "content": (
                "# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
                "def test_add_task():\n    assert eval('1') == 1\n"  # unsafe: blocks
            )
        }
    )
    still_weak = generated[0].content.replace("eval('1')", "exec('1')")
    edit = TestEdit(
        path=generated[0].path,
        expected_sha256=hashlib.sha256(generated[0].content.encode()).hexdigest(),
        content=still_weak,
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in clean_reviews()),
            says(edit),
        ]
    )
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    agent = TestAgent()
    outcome = await agent.draft(ctx)

    assert outcome.questions
    assert len(llm.calls) == 8
    assert agent.candidate is not None
    assert any(item.rule == "unsafe-test-call" for item in agent.candidate.findings)
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_plan_questions_stop_before_writers_and_leave_head_unchanged(tmp_path: Path) -> None:
    llm = ScriptedLLM(
        [says(TestPlanningOutput(questions=["What observable result defines the timeout?"]))]
    )
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    outcome = await TestAgent().draft(ctx)

    assert outcome.questions == ["What observable result defines the timeout?"]
    assert len(llm.calls) == 1
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_invalid_plan_returns_focused_findings_without_writer_or_write(
    tmp_path: Path,
) -> None:
    output = planning_output()
    output.scenarios[0].requirements = ["REQ-404"]
    llm = ScriptedLLM([says(output), says(output)])
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    outcome = await TestAgent().draft(ctx)

    assert len(llm.calls) == 2
    assert outcome.questions and "unknown-requirement" in outcome.summary
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_a_complete_plan_with_side_questions_is_used_not_refused(tmp_path: Path) -> None:
    """Found in the expenses walkthrough (CHG-1): the planner returned 57 scenarios plus two
    non-blocking questions three times in a row; 'either scenarios or questions' rejected every
    answer and P5 failed after seven minutes. A complete plan is not blocked by side questions."""
    from .test_sandbox_flow import RecordingAdapter, report, scripts

    with_questions = planning_output().model_copy(
        update={"questions": ["Is an HTML inspection enough for CON-3?"]}
    )
    llm = ScriptedLLM([says(with_questions), *scripts()[1:]])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report())

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None
    assert outcome.questions == []


@pytest.mark.asyncio
async def test_model_bookkeeping_slips_are_corrected_instead_of_discarding_the_draft(
    tmp_path: Path,
) -> None:
    """Audit after the tic-tac-toe walkthrough: a writer naming another path, or a reviewer
    finding naming another file or an unknown scenario, discarded a whole 15-minute draft.
    aise knows which file each call was for and corrects the label instead."""
    generated = generated_files()
    misnamed = [
        generated[0].model_copy(update={"path": "tests/unit/test_wrong_name.py"}),
        *generated[1:],
    ]
    reviews = clean_reviews()
    reviews[0] = TestReview(
        findings=[
            TestFinding(
                rule="review-oracle",
                severity="warning",
                message="Name the observable result.",
                scenario_id="TST-404",
                path="tests/somewhere/else.py",
            )
        ]
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in misnamed),
            *(says(item) for item in reviews),
        ]
    )
    ctx = context(tmp_path, llm)

    candidate = await reviewed_candidate(TestAgent(), ctx)

    assert generated[0].path in candidate.files
    assert "tests/unit/test_wrong_name.py" not in candidate.files
    [finding] = [item for item in candidate.findings if item.rule == "review-oracle"]
    assert (finding.path, finding.scenario_id) == (generated[0].path, None)


def test_test_writers_see_the_public_surface_of_every_project_module() -> None:
    """Found in the group-chat end-to-end run: the tests guessed `Language.ENGLISH` and
    `MessageView.author_id`; the real names (`Language.EN`, `author_name`) were in modules that
    were no scenario's code target, so the writer and the editor never saw them and three
    repair rounds failed on the type check."""
    from aise.adapters.python import PythonAdapter
    from aise.phases.testing.agent import _project_surface

    code = PythonAdapter().code_model(
        {
            "src/chat/language.py": (
                "from enum import Enum\n\n\nclass Language(Enum):\n    EN = 'en'\n    DE = 'de'\n"
            ),
            "src/chat/view.py": (
                "from dataclasses import dataclass\n\n\n@dataclass\nclass MessageView:\n"
                "    author_name: str\n    text: str\n\n    def short(self, limit: int) -> str:\n"
                "        return self.text[:limit]\n\n    def _hidden(self) -> None:\n        pass\n"
            ),
        }
    )

    surface = _project_surface(code)

    assert "class Language(Enum): EN, DE" in surface
    assert "author_name: str" in surface and "short(limit: int) -> str" in surface
    assert "_hidden" not in surface
