from collections import Counter
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent
from aise.phases.codegen import CodeFinding, render_pyproject, render_readme
from aise.phases.design import model_text, render
from aise.phases.design.model import DESIGN_FILE
from aise.store import ArtifactKind, Author, FileChange, Workspace
from tests.phases.design.eval.cases import Case

from .conftest import REQUIREMENTS, clean_files, todo_model, todo_plan
from .eval import harness as eval_harness
from .eval.cases import EvalCase
from .eval.harness import EvalRecorder, export_fixture, inspect_result, run_case
from .eval.reporting import EvalResult


def test_eval_recorder_tracks_stage_models_calls_and_tokens() -> None:
    result = EvalResult(case=_fixture_case())
    models: Counter[str] = Counter()
    recorder = EvalRecorder(result, models)

    recorder(AgentEvent(run_id="1", agent="code-writer", kind="start"))
    recorder(AgentEvent(run_id="1", agent="code-writer", kind="model_call"))
    recorder(
        AgentEvent(
            run_id="1",
            agent="code-writer",
            kind="message",
            payload={"model": "provider/model"},
        )
    )
    recorder(
        AgentEvent(
            run_id="1",
            agent="code-writer",
            kind="finish",
            payload={"prompt_tokens": 120, "completion_tokens": 30},
        )
    )
    recorder(AgentEvent(run_id="2", agent="design-domain", kind="model_call"))

    assert result.stage == "writer"
    assert result.calls == 2
    assert result.design_calls == 1
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 30
    assert models == {"provider/model": 1}


def test_eval_recorder_preserves_repair_findings_without_source_text() -> None:
    result = EvalResult(case=_fixture_case())
    recorder = EvalRecorder(result, Counter())
    task = """\
Repair component: Storage

Errors to repair:
[{"rule":"semantic-storage","severity":"error","message":"Handle missing records",\
"path":"src/todo/repository.py","element":null,"design_ref":null}]

Current component source files:
{"src/todo/repository.py":"PRIVATE SOURCE"}
"""

    recorder(
        AgentEvent(
            run_id="1",
            agent="code-editor",
            kind="start",
            payload={"task": task},
        )
    )

    assert result.stage == "repair"
    assert result.error_findings == [
        "semantic-storage (src/todo/repository.py): Handle missing records"
    ]
    assert all("PRIVATE SOURCE" not in finding for finding in result.error_findings)


def test_static_inspection_proves_alignment_and_complete_traces(tmp_path: Path) -> None:
    adapter = PythonAdapter()
    workspace = Workspace.create(
        tmp_path / "workspace",
        name="todo",
        description="fixture",
        extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
    )
    workspace.save_requirements(REQUIREMENTS, Author(kind="developer", name="eval"), "req")
    design = todo_model()
    design_files = {DESIGN_FILE: model_text(design), **render(design)}
    workspace.save(
        [FileChange(path=path, content=content) for path, content in design_files.items()],
        Author(kind="agent", name="design-agent"),
        "stored design",
    )
    plan = todo_plan()
    generated = {
        **clean_files(),
        "pyproject.toml": render_pyproject(plan),
        "README.md": render_readme(plan, []),
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in generated.items()],
        Author(kind="agent", name="code-agent"),
        "draft code",
    )
    result = EvalResult(case=_fixture_case())

    inspect_result(result, workspace, adapter, design)

    assert result.stage == "complete"
    assert result.class_alignment.complete
    assert result.requirement_traces.complete
    assert result.use_case_traces.complete
    assert result.class_traces.complete
    assert result.error_findings == []
    assert result.warning_findings == []
    assert result.dependencies == []
    assert result.files == sorted(generated)


def test_warning_merge_deduplicates_readme_copy_of_a_deterministic_finding() -> None:
    warning = CodeFinding(
        rule="dynamic-call",
        severity="warning",
        message="sequence add-task uses best-effort dynamic dispatch",
        element="TaskService->TaskRepository.save",
        design_ref="sequence:add-task",
    )
    readme = render_readme(todo_plan(), [warning])

    merged = eval_harness._warning_findings([warning], readme)

    assert merged == [
        "dynamic-call (TaskService->TaskRepository.save): "
        "sequence add-task uses best-effort dynamic dispatch"
    ]


def test_warning_merge_preserves_readme_only_semantic_findings() -> None:
    warning = CodeFinding(
        rule="semantic-boundary",
        severity="warning",
        message="Document the external retry policy",
        path="src/todo/service.py",
    )
    readme = render_readme(todo_plan(), [warning])

    merged = eval_harness._warning_findings([], readme)

    assert merged == [
        "**semantic-boundary**: Document the external retry policy (src/todo/service.py)"
    ]


def test_export_fixture_stores_a_complete_validated_p4_result(tmp_path: Path) -> None:
    assert Path(__file__).parents[1] / "testing" / "eval" / "sources" == eval_harness.FIXTURES
    workspace = _workspace(tmp_path / "workspace")
    target = tmp_path / "sources" / "todo"

    export_fixture(workspace, target)

    stored = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert {
        "README.md",
        "code-plan.json",
        "design/design.json",
        "pyproject.toml",
        "requirements.md",
        "src/todo/domain.py",
    } <= stored
    assert any(path.startswith("design/") and path.endswith(".mmd") for path in stored)
    assert (target / "code-plan.json").read_text() == todo_plan().model_dump_json(indent=2) + "\n"


def test_export_fixture_refuses_incomplete_input_without_touching_the_target(
    tmp_path: Path,
) -> None:
    empty = Workspace.create(tmp_path / "empty", name="empty", description="fixture", extractors={})
    target = tmp_path / "sources" / "todo"
    target.mkdir(parents=True)
    marker = target / "keep.txt"
    marker.write_text("previous fixture")

    with pytest.raises(ValueError, match="cannot export an incomplete P4 fixture"):
        export_fixture(empty, target)

    assert marker.read_text() == "previous fixture"
    assert sorted(path.name for path in target.iterdir()) == ["keep.txt"]
    assert not (tmp_path / "sources" / ".todo.exporting").exists()


def test_export_is_limited_to_fully_validated_p4_results() -> None:
    complete = EvalResult(case=_fixture_case())
    complete.stage = "complete"
    complete.files = ["src/todo/domain.py"]
    complete.calls = 1
    complete.class_alignment = eval_harness.Coverage(covered=1, total=1)
    complete.requirement_traces = eval_harness.Coverage(covered=1, total=1)
    complete.use_case_traces = eval_harness.Coverage(covered=1, total=1)
    complete.class_traces = eval_harness.Coverage(covered=1, total=1)

    assert eval_harness._fixture_ready(complete)

    for changed in (
        lambda result: setattr(result, "error", "failed"),
        lambda result: result.error_findings.append("static error"),
        lambda result: result.warning_findings.append("placeholder (src/todo/x.py): body is pass"),
        lambda result: setattr(result, "class_alignment", eval_harness.Coverage()),
        lambda result: setattr(result, "requirement_traces", eval_harness.Coverage()),
        lambda result: setattr(result, "use_case_traces", eval_harness.Coverage()),
        lambda result: setattr(result, "class_traces", eval_harness.Coverage()),
        lambda result: setattr(result, "stage", "repair"),
        lambda result: setattr(result, "files", []),
        lambda result: setattr(result, "calls", 0),
    ):
        result = EvalResult(case=_fixture_case())
        result.stage = "complete"
        result.files = ["src/todo/domain.py"]
        result.calls = 1
        result.class_alignment = eval_harness.Coverage(covered=1, total=1)
        result.requirement_traces = eval_harness.Coverage(covered=1, total=1)
        result.use_case_traces = eval_harness.Coverage(covered=1, total=1)
        result.class_traces = eval_harness.Coverage(covered=1, total=1)
        changed(result)
        assert not eval_harness._fixture_ready(result)

    complete.warning_findings.append(
        "**placeholder-fallback**: startup guesses between two construction paths"
    )
    assert eval_harness._fixture_ready(complete)


async def test_run_case_retains_fixture_failure_without_starting_models(tmp_path: Path) -> None:
    missing = EvalCase(source=_fixture_case().source, design_fixture=tmp_path / "missing.json")

    result = await run_case(missing, tmp_path / "runs", Counter())

    assert result.stage == "stored-design"
    assert "stored P2 design is missing" in (result.error or "")
    assert result.error_findings and "run-failure (stored-design)" in result.error_findings[0]
    assert result.calls == 0
    assert result.design_calls == 0
    assert result.seconds >= 0


async def test_run_cases_closes_cached_model_clients(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = False

    async def close_clients() -> None:
        nonlocal closed
        closed = True

    monkeypatch.setattr(eval_harness, "close_litellm_async_clients", close_clients)

    results = await eval_harness.run_cases([], tmp_path, Counter())

    assert results == []
    assert closed


def _fixture_case() -> EvalCase:
    source = Case("todo", "fixture", REQUIREMENTS, "offline test fixture")
    return EvalCase(source=source, design_fixture=Path("unused.json"))


def _workspace(root: Path) -> Workspace:
    adapter = PythonAdapter()
    workspace = Workspace.create(
        root,
        name="todo",
        description="fixture",
        extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
    )
    workspace.save_requirements(REQUIREMENTS, Author(kind="developer", name="eval"), "req")
    design = todo_model()
    workspace.save(
        [
            FileChange(path=path, content=content)
            for path, content in {DESIGN_FILE: model_text(design), **render(design)}.items()
        ],
        Author(kind="agent", name="design-agent"),
        "stored design",
    )
    plan = todo_plan()
    workspace.save(
        [
            FileChange(path=path, content=content)
            for path, content in {
                **clean_files(),
                "pyproject.toml": render_pyproject(plan),
                "README.md": render_readme(plan, []),
            }.items()
        ],
        Author(kind="agent", name="code-agent"),
        "draft code",
    )
    return workspace
