"""Real-model P5 evaluation over stored P2/P4 fixtures."""

import time
from collections import Counter
from pathlib import Path

from litellm import close_litellm_async_clients

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent, AgentRunner, LLMClient
from aise.core.llm import create_runner
from aise.phases.codegen import check_code, load_plan, render_pyproject
from aise.phases.codegen import check_plan as check_code_plan
from aise.phases.design import model_text
from aise.phases.design.model import DESIGN_FILE
from aise.phases.design.render import render as render_design
from aise.phases.testing import (
    CompletedExecution,
    TestAgent,
    load_mutation_report,
    load_run_sequence,
    load_test_plan,
)
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.workflow import Phase, PhaseContext, PhaseState, Status
from aise.workflow.conversation import Conversations
from aise.workflow.state import load_state, persist

from .cases import EvalCase
from .reporting import Coverage, EvalResult

DEVELOPER = Author(kind="developer", name="eval")
AGENT = Author(kind="agent", name="testing-agent")
_STAGES = {
    "test-planner": "planner",
    "test-writer": "writer",
    "test-reviewer": "reviewer",
    "test-editor": "repair",
    "test-diagnostician": "diagnosis",
}


class EvalRecorder:
    """Collect durable call/token evidence from agent-core events as one case runs."""

    def __init__(self, result: EvalResult, models: Counter[str]) -> None:
        self.result = result
        self.models = models

    def __call__(self, event: AgentEvent) -> None:
        if event.kind == "start":
            self.result.stage = _STAGES.get(event.agent, event.agent)
        elif event.kind == "model_call":
            self.result.calls += 1
        elif event.kind == "message" and event.payload.get("model"):
            self.models[str(event.payload["model"])] += 1
        elif event.kind == "finish":
            self.result.prompt_tokens += _integer(event.payload.get("prompt_tokens"))
            self.result.completion_tokens += _integer(event.payload.get("completion_tokens"))


async def run_cases(cases: list[EvalCase], root: Path, models: Counter[str]) -> list[EvalResult]:
    """Run cases independently and close cached transports before loop teardown."""
    try:
        return [await run_case(case, root, models) for case in cases]
    finally:
        await close_litellm_async_clients()


async def run_case(
    case: EvalCase,
    root: Path,
    models: Counter[str],
    *,
    llm: LLMClient | None = None,
    adapter: PythonAdapter | None = None,
) -> EvalResult:
    result = EvalResult(case=case)
    started = time.monotonic()
    try:
        design = case.load_design()
        code_plan, stored_files = case.load_code()
        adapter = adapter or PythonAdapter()
        workspace = Workspace.create(
            root / case.name,
            name=case.name,
            description=case.description,
            extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
        )
        workspace.save_requirements(case.requirements, DEVELOPER, "approved requirements")
        approved = {
            **stored_files,
            DESIGN_FILE: model_text(design),
            **render_design(design),
            "pyproject.toml": stored_files.get("pyproject.toml", render_pyproject(code_plan)),
        }
        workspace.save(
            [
                FileChange(path=path, content=content)
                for path, content in sorted(approved.items())
                if path != "requirements.md"
            ],
            AGENT,
            "stored approved design and code plan",
        )
        result.stage = "stored-inputs"
        source = {path: content for path, content in approved.items() if path.startswith("src/")}
        code = adapter.code_model(source)
        if not code.modules:
            raise FileNotFoundError(f"stored P4 source fixture has no src/** files for {case.name}")
        findings = [
            item
            for item in [
                *check_code_plan(code_plan, design, case.requirements),
                *check_code(code_plan, design, case.requirements, source, code),
            ]
            if item.severity == "error"
        ]
        if findings:
            raise ValueError(
                "stored P4 code plan does not match its approved inputs: "
                + "; ".join(f"{item.rule}: {item.message}" for item in findings)
            )
        state = load_state(workspace)
        head = workspace.history(limit=1)[0].sha
        for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
            phase_state = state.phases[phase]
            phase_state.status = Status.APPROVED
            phase_state.approved_sha = head
            phase_state.approved_by = DEVELOPER.name
        state.last_seen_sha = head
        persist(
            workspace,
            state,
            Conversations(workspace),
            DEVELOPER,
            "approve stored inputs",
        )
        if load_plan(workspace) != code_plan:
            raise ValueError("stored pyproject.toml does not encode the stored code plan")
        recorder = EvalRecorder(result, models)
        runner = (
            AgentRunner(llm, events=recorder) if llm is not None else create_runner(events=recorder)
        )
        ctx = PhaseContext(
            workspace=workspace,
            runner=runner,
            adapter=adapter,
            conversation=[],
            author=AGENT,
            developer=DEVELOPER,
            phases={Phase.CODE: PhaseState(status=Status.APPROVED)},
        )
        result.stage = "agent"
        agent = TestAgent()
        outcome = await agent.draft(ctx)
        result.files = sorted(
            path for path in workspace.files(ArtifactKind.TEST) if path.endswith(".py")
        )
        result.findings = list(outcome.questions)
        if outcome.commit is None:
            result.stage = "needs_input" if outcome.questions else "incomplete"
            result.seconds = time.monotonic() - started
            return result
        if (workspace.root / "tests/aise-plan.json").is_file():
            plan = load_test_plan(workspace)
            result.scenarios = len(plan.scenarios)
            result.requirement_traces = trace_coverage(plan, "requirements")
            result.use_case_traces = trace_coverage(plan, "use_cases")
        sequence = load_run_sequence(workspace)
        result.selected_runs = sum(run.kind == "selected" for run in sequence.runs)
        result.full_runs = sum(run.kind == "full" for run in sequence.runs)
        result.final_full_run_id = sequence.final_full_run_id
        final = next(
            (run for run in reversed(sequence.runs) if run.id == sequence.final_full_run_id),
            None,
        )
        if final is None:
            result.findings.append("the generated suite has no final full run")
        elif isinstance(final.execution, CompletedExecution):
            report = final.execution.report
            result.line_coverage = _aggregate(report.coverage_details, "statements")
            result.branch_coverage = _aggregate(report.coverage_details, "branches")
            if sequence.final_full_run_id is None or report.status != "passed":
                result.findings.append(f"the initial full run did not pass ({report.status})")
        else:
            result.findings.append(
                f"the initial full run did not complete ({final.execution.stage})"
            )
        result.stage = "mutation"
        mutation_outcome = await agent.revise(ctx, "Analyze test strength")
        mutations = load_mutation_report(workspace)
        result.mutation_outcomes = [item.outcome for item in mutations.results]
        result.defect_proof = mutations.defect_proof is not None
        result.findings.extend(mutation_outcome.questions)
        if mutation_outcome.commit is None:
            raise ValueError("mutation analysis returned no committed evidence")
        result.stage = "complete"
    except Exception as exc:  # reported before the eval assertions, never hidden
        result.error = repr(exc)
        result.stage = result.stage or "setup"
    result.seconds = time.monotonic() - started
    return result


def trace_coverage(plan, attribute: str) -> Coverage:
    targets = {ref for scenario in plan.scenarios for ref in getattr(scenario, attribute)}
    covered = {
        ref
        for scenario in plan.scenarios
        if scenario.automated
        for ref in getattr(scenario, attribute)
    }
    return Coverage(covered=len(covered), total=len(targets))


def _aggregate(details, kind: str) -> float | None:
    if kind == "statements":
        covered = sum(item.statements_covered for item in details.values())
        total = sum(item.statements_total for item in details.values())
    else:
        covered = sum(item.branches_covered or 0 for item in details.values())
        total = sum(item.branches_total or 0 for item in details.values())
    return covered / total if total else None


def _integer(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0
