"""Real-model P4 evaluation harness with static-only generated-code inspection."""

import json
import os
import shutil
import time
from collections import Counter
from pathlib import Path

from litellm import close_litellm_async_clients

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent
from aise.core.llm import create_runner
from aise.phases.codegen import CodeAgent, check_code, load_plan, load_runtime
from aise.phases.codegen.models import CodeFinding
from aise.phases.design import model_text, render
from aise.phases.design.model import DESIGN_FILE, DesignModel
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.store.trace import TraceIndex
from aise.workflow import PhaseContext

from .cases import EvalCase
from .reporting import Coverage, EvalResult

FIXTURES = Path(__file__).parents[2] / "testing" / "eval" / "sources"

_STAGES = {
    "code-planner": "planner",
    "code-writer": "writer",
    "code-reviewer": "reviewer",
    "code-editor": "repair",
}


class EvalRecorder:
    """Collect durable call evidence from agent-core events as a case runs."""

    def __init__(self, result: EvalResult, models: Counter[str]) -> None:
        self.result = result
        self.models = models

    def __call__(self, event: AgentEvent) -> None:
        if event.kind == "start":
            self.result.stage = _STAGES.get(event.agent, event.agent)
            if event.agent == "code-editor":
                task = event.payload.get("task")
                if isinstance(task, str):
                    self.result.error_findings.extend(_repair_findings(task))
        elif event.kind == "model_call":
            self.result.calls += 1
            if event.agent.startswith("design-"):
                self.result.design_calls += 1
        elif event.kind == "message" and event.payload.get("model"):
            self.models[str(event.payload["model"])] += 1
        elif event.kind == "finish":
            self.result.prompt_tokens += _integer(event.payload.get("prompt_tokens"))
            self.result.completion_tokens += _integer(event.payload.get("completion_tokens"))


async def run_cases(cases: list[EvalCase], root: Path, models: Counter[str]) -> list[EvalResult]:
    """Run selected cases and release LiteLLM's cached async transports before loop teardown."""
    try:
        return [await run_case(case, root, models) for case in cases]
    finally:
        await close_litellm_async_clients()


async def run_case(case: EvalCase, root: Path, models: Counter[str]) -> EvalResult:
    """Run real P4 agents from a stored P2 fixture and retain every observable failure."""
    result = EvalResult(case=case)
    started = time.monotonic()
    try:
        adapter = PythonAdapter()
        workspace = Workspace.create(
            root / case.name,
            name=case.name,
            description=case.description,
            extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
        )
        workspace.save_requirements(
            case.requirements,
            Author(kind="developer", name="eval"),
            "Approved evaluation requirements",
        )
        result.stage = "stored-design"
        design = case.load_design()
        design_files = {DESIGN_FILE: model_text(design), **render(design)}
        workspace.save(
            [FileChange(path=path, content=content) for path, content in design_files.items()],
            Author(kind="agent", name="design-fixture"),
            "Load approved stored design",
        )

        recorder = EvalRecorder(result, models)
        context = PhaseContext(
            workspace=workspace,
            runner=create_runner(events=recorder),
            adapter=adapter,
            conversation=[],
            author=Author(kind="agent", name="code-agent"),
        )
        outcome = await CodeAgent().draft(context)
        if outcome.commit is None:
            raise RuntimeError("code agent returned no committed draft")
        inspect_result(result, workspace, adapter, design)
        if os.environ.get("AISE_EVAL_EXPORT_FIXTURES") == "1" and _fixture_ready(result):
            export_fixture(workspace, FIXTURES / case.name)
    except Exception as exc:  # the report is the durable failure evidence
        result.error = repr(exc)
        result.error_findings.append(f"run-failure ({result.stage}): {type(exc).__name__}: {exc}")
    finally:
        result.seconds = time.monotonic() - started
    return result


def _fixture_ready(result: EvalResult) -> bool:
    """A P4 fixture may only be stored from a run that passes every P4 live gate."""
    return (
        result.stage == "complete"
        and result.error is None
        and not result.error_findings
        and not any(item.casefold().startswith("placeholder (") for item in result.warning_findings)
        and result.class_alignment.complete
        and result.requirement_traces.complete
        and result.use_case_traces.complete
        and result.class_traces.complete
        and bool(result.files)
        and result.calls > 0
    )


def export_fixture(workspace: Workspace, target: Path) -> None:
    """Store a successful, validated P4 workspace as immutable P5 input.

    The target is replaced only after the complete fixture has been written and verified, so a
    failed export never leaves a half-written P4 source fixture behind.
    """
    required = {"pyproject.toml", "README.md", "design/design.json", "requirements.md"}
    available = set(workspace.files())
    missing = sorted(required - available)
    if missing:
        raise ValueError("cannot export an incomplete P4 fixture: missing " + ", ".join(missing))

    paths = sorted(
        path
        for path in available
        if path.startswith("src/")
        or path.startswith("design/")
        or path in {"pyproject.toml", "README.md", "requirements.md"}
    )
    plan = load_plan(workspace)
    staging = target.with_name(f".{target.name}.exporting")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        for path in paths:
            destination = staging / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(workspace.read(path))
        (staging / "code-plan.json").write_text(plan.model_dump_json(indent=2) + "\n")
        if not (staging / "code-plan.json").is_file():
            raise ValueError("cannot export a P4 fixture without its code plan")

        if target.exists():
            previous = target.with_name(f".{target.name}.previous")
            if previous.exists():
                shutil.rmtree(previous)
            target.rename(previous)
            try:
                staging.rename(target)
            except Exception:
                previous.rename(target)
                raise
            shutil.rmtree(previous)
        else:
            staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def inspect_result(
    result: EvalResult,
    workspace: Workspace,
    adapter: PythonAdapter,
    design: DesignModel,
) -> None:
    """Inspect generated data and source syntax without importing or executing the project."""
    result.stage = "inspection"
    plan = load_plan(workspace)
    load_runtime(workspace)
    generated_paths = [
        path
        for path in workspace.files()
        if path.startswith("src/") or path in {"README.md", "pyproject.toml"}
    ]
    generated = {path: workspace.read(path) for path in generated_paths}
    model = adapter.code_model(generated)
    findings = check_code(plan, design, result.case.requirements, generated, model)

    result.files = sorted(generated_paths)
    result.dependencies = sorted(item.requirement for item in plan.dependencies)
    result.error_findings = [_finding_text(item) for item in findings if item.severity == "error"]
    deterministic_warnings = [item for item in findings if item.severity == "warning"]
    result.warning_findings = _warning_findings(
        deterministic_warnings, generated.get("README.md", "")
    )

    local_classes = sorted(item.name for item in design.classes if item.stereotype != "external")
    code_classes = {item.name for item in model.classes()}
    result.class_alignment = Coverage(
        covered=sum(name in code_classes for name in local_classes),
        total=len(local_classes),
    )

    traces = workspace.trace_index()
    functional_requirements = [
        item.id for item in result.case.requirements.requirements if item.type == "functional"
    ]
    result.requirement_traces = _code_coverage(traces, functional_requirements)
    result.use_case_traces = _code_coverage(traces, [item.id for item in design.use_cases])
    result.class_traces = _code_coverage(traces, [f"class:{name}" for name in local_classes])
    result.stage = "complete"


def _code_coverage(index: TraceIndex, targets: list[str]) -> Coverage:
    covered = sum(
        any(reference.kind is ArtifactKind.CODE for reference in index.realisations(target))
        for target in targets
    )
    return Coverage(covered=covered, total=len(targets))


def _finding_text(finding: CodeFinding) -> str:
    context = finding.path or finding.element or finding.design_ref or "code"
    return f"{finding.rule} ({context}): {finding.message}"


def _repair_findings(task: str) -> list[str]:
    """Keep only validated finding data from a repair task, never its supplied source."""
    _, marker, tail = task.partition("Errors to repair:\n")
    if not marker:
        return []
    payload, separator, _ = tail.partition("\n\nCurrent component source files:")
    if not separator:
        return []
    try:
        raw = json.loads(payload)
        if not isinstance(raw, list):
            return []
        findings = [CodeFinding.model_validate(item) for item in raw]
    except (TypeError, ValueError):
        return []
    return [_finding_text(finding) for finding in findings]


def _warning_findings(findings: list[CodeFinding], readme: str) -> list[str]:
    merged = [_finding_text(finding) for finding in findings]
    for documented in _readme_warnings(readme):
        duplicate = any(
            documented == f"**{finding.rule}**: {finding.message}"
            or documented.startswith(f"**{finding.rule}**: {finding.message} (")
            for finding in findings
        )
        if not duplicate:
            merged.append(documented)
    return sorted(set(merged))


def _readme_warnings(readme: str) -> list[str]:
    _, marker, tail = readme.partition("## Known warnings")
    if not marker:
        return []
    return [
        line.removeprefix("- ").strip()
        for line in tail.splitlines()
        if line.startswith("- ") and line.strip() != "- None"
    ]


def _integer(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0
