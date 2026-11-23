"""Real-model P6 evaluation over the stored, approved P1-P5 showcase inputs and real Docker.

Upstream phases are never regenerated: the workspace is seeded from
`tests/phases/testing/eval/sources/<case>/` and P1-P5 are marked approved, like the P5 harness.
"""

import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from litellm import close_litellm_async_clients

from aise.adapters.python import PythonAdapter
from aise.adapters.sandbox import Sandbox
from aise.core import AgentEvent
from aise.core.llm import create_runner
from aise.phases.deployment import (
    CompletedVerification,
    DeploymentAgent,
    load_deployment_plan,
    load_deployment_report,
)
from aise.phases.deployment.models import CliProbe, HttpProbe
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.workflow import Phase, Status, Workflow
from aise.workflow.conversation import Conversations
from aise.workflow.state import load_state, persist

SOURCES = Path(__file__).parents[2] / "testing" / "eval" / "sources"
DEVELOPER = Author(kind="developer", name="eval")
# Stored developer answer for the honest group-chat TLS question (spec: stage 2 replay).
TLS_ANSWER = (
    "Accept plain HTTP for the local deployment: TLS is out of scope for the demo. "
    "Keep the HTTPS requirement visible as a known deviation."
)


@dataclass
class EvalCase:
    name: str
    answer: str | None = None  # replayed when the first draft asks


CASES = [EvalCase("todo-cli"), EvalCase("library-web"), EvalCase("group-chat", TLS_ANSWER)]


def selected_cases() -> list[EvalCase]:
    wanted = {n.strip() for n in os.environ.get("AISE_EVAL_CASES", "").split(",") if n.strip()}
    return [case for case in CASES if not wanted or case.name in wanted]


@dataclass
class EvalResult:
    case: EvalCase
    stage: str = "setup"
    error: str | None = None
    questions: list[str] = field(default_factory=list)
    answered: bool = False
    status: str | None = None
    phase_status: str | None = None
    targets: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    probes: list[str] = field(default_factory=list)
    probe_results: list[str] = field(default_factory=list)
    stages: list[str] = field(default_factory=list)
    deviations: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    diagnoses: list[str] = field(default_factory=list)
    image_mb: float | None = None
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0


class EvalRecorder:
    def __init__(self, result: EvalResult, models: Counter[str]) -> None:
        self.result = result
        self.models = models

    def __call__(self, event: AgentEvent) -> None:
        if event.kind == "start":
            self.result.stage = event.agent
        elif event.kind == "model_call":
            self.result.calls += 1
        elif event.kind == "message" and event.payload.get("model"):
            self.models[str(event.payload["model"])] += 1
        elif event.kind == "finish":
            self.result.prompt_tokens += int(event.payload.get("prompt_tokens") or 0)
            self.result.completion_tokens += int(event.payload.get("completion_tokens") or 0)


def seeded_workflow(root: Path, case: EvalCase, recorder: EvalRecorder) -> Workflow:
    adapter = PythonAdapter()
    source = SOURCES / case.name
    workspace = Workspace.create(
        root / case.name,
        name=case.name,
        description=f"{case.name} showcase (stored approved inputs)",
        extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
    )
    files = {"requirements.md": (source / "requirements.md").read_text()}
    files["pyproject.toml"] = (source / "pyproject.toml").read_text()
    for path in sorted([*(source / "design").glob("*"), *(source / "src").rglob("*")]):
        if path.is_file() and "__pycache__" not in path.parts:
            files[path.relative_to(source).as_posix()] = path.read_text()
    workspace.save(
        [FileChange(path=p, content=t) for p, t in sorted(files.items())],
        DEVELOPER,
        "stored approved inputs",
    )
    state = load_state(workspace)
    head = workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE, Phase.TESTS):
        state.phases[phase].status = Status.APPROVED
        state.phases[phase].approved_sha = head
        state.phases[phase].approved_by = DEVELOPER.name
    state.last_seen_sha = head
    persist(workspace, state, Conversations(workspace), DEVELOPER, "approve stored inputs")
    from aise.web.standin import stand_in_agents

    agents = stand_in_agents()
    agents[Phase.DEPLOYMENT] = DeploymentAgent(Sandbox())
    return Workflow.open(
        workspace.root,
        agents,
        runner=create_runner(events=recorder),
        adapter=adapter,
        developer=DEVELOPER,
    )


async def run_case(case: EvalCase, root: Path, models: Counter[str]) -> EvalResult:
    result = EvalResult(case=case)
    started = time.monotonic()
    try:
        workflow = seeded_workflow(root, case, EvalRecorder(result, models))
        result.stage = "draft"
        outcome = await workflow.start(Phase.DEPLOYMENT)
        result.questions = list(outcome.questions)
        if outcome.questions and case.answer and load_deployment_plan(workflow.workspace) is None:
            result.answered = True
            result.stage = "answer"
            outcome = await workflow.revise(Phase.DEPLOYMENT, case.answer)
            result.questions = list(outcome.questions)
        collect(result, workflow)
        result.stage = "complete"
    except Exception as exc:  # recorded in the report before any assertion
        result.error = f"{type(exc).__name__}: {exc}"[:2000]
    result.seconds = time.monotonic() - started
    return result


def collect(result: EvalResult, workflow: Workflow) -> None:
    workspace = workflow.workspace
    result.phase_status = workflow.status().phases[Phase.DEPLOYMENT].status.value
    result.files = sorted(p for p in workspace.files(ArtifactKind.DEPLOYMENT))
    plan = load_deployment_plan(workspace)
    report = load_deployment_report(workspace)
    if plan is not None:
        result.targets = [f"{t.kind} {t.node}" for t in plan.targets]
        result.targets += [f"{r.role} {r.node}" for r in plan.node_roles]
        for probe in plan.probes:
            if isinstance(probe, HttpProbe):
                text = f"{probe.id} GET {probe.path} → {probe.expect_status}"
            else:
                assert isinstance(probe, CliProbe)
                text = f"{probe.id} run.sh {' '.join(probe.args)} → exit {probe.expect_exit}"
                if probe.stdout_contains:
                    text += f", prints {probe.stdout_contains!r}"
            refs = ", ".join(getattr(s, "ref", "developer") for s in probe.sources)
            result.probes.append(f"{text} ({refs})")
        result.deviations = [
            f"{d.rule} ({d.subject}): “{d.approval.excerpt}”" for d in plan.deviations
        ]
    if report is not None:
        result.status = report.status
        result.mismatches = [
            f"{r.aspect} {r.subject}: {r.finding_rule}"
            for r in report.matrix
            if r.status == "mismatch"
        ]
        result.findings = [f"{f.severity} {f.rule}: {f.message[:200]}" for f in report.findings]
        result.diagnoses = [f"{d.id} ({d.owner}): {d.explanation[:300]}" for d in report.diagnoses]
        verification = report.verification
        if isinstance(verification, CompletedVerification):
            result.stages = [f"{s.stage}:{s.outcome}" for s in verification.stages]
            result.probe_results = [
                f"{p.probe_id}/{p.attempt}: {p.outcome} ({_observed(p.status_code, p.exit_code)})"
                for p in verification.probes
            ]
            if verification.image is not None:
                result.image_mb = verification.image.size_bytes / 1_000_000
        else:
            result.stages = [f"{verification.stage}:error ({verification.message[:200]})"]


def _observed(status: int | None, exit_code: int | None) -> str:
    return str(status if status is not None else exit_code)


async def run_cases(cases: list[EvalCase], root: Path, models: Counter[str]) -> list[EvalResult]:
    try:
        return [await run_case(case, root, models) for case in cases]
    finally:
        await close_litellm_async_clients()


def write_report(results: list[EvalResult], models: Counter[str], partial: bool) -> Path:
    model = models.most_common(1)[0][0] if models else "unknown"
    slug = re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-")
    names = "-".join(r.case.name for r in results)
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    path = (
        Path(__file__).parents[4]
        / "docs"
        / "eval"
        / (f"deployment-{day}-{slug}" + (f"-partial-{names}" if partial else "") + ".md")
    )
    lines = [
        f"# P6 eval: deployment ({day})",
        "",
        "Models used (answers per model): "
        + (", ".join(f"{m} x{n}" for m, n in models.most_common()) or "none"),
        "",
        "Inputs are the stored, approved P1-P5 showcase artefacts; no upstream agent runs. "
        "Verification runs in the real Docker sandbox (no internet, no published ports).",
        "",
        "| Case | Stage | Phase | Run | Answered | Targets | Probes | Deviations | Mismatches "
        "| Image MB | Calls | Tokens (in + out) | Seconds |",
        "|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r.case.name} | {r.stage} | {r.phase_status or '-'} | {r.status or '-'} | "
            f"{'yes' if r.answered else 'no'} | {len(r.targets)} | {len(r.probes)} | "
            f"{len(r.deviations)} | {len(r.mismatches)} | "
            f"{f'{r.image_mb:.0f}' if r.image_mb else '-'} | {r.calls} | "
            f"{r.prompt_tokens:,} + {r.completion_tokens:,} | {r.seconds:.1f} |"
        )
    lines += ["", "## Details"]
    for r in results:
        lines += ["", f"### {r.case.name}", ""]
        if r.error:
            lines.append(f"- **error**: {r.error}")
        sections = [
            ("targets", r.targets), ("files", r.files), ("probes (planned)", r.probes),
            ("probe results", r.probe_results), ("stages", r.stages),
            ("deviations", r.deviations), ("matrix mismatches", r.mismatches),
            ("findings", r.findings), ("diagnoses", r.diagnoses),
            ("open questions", r.questions),
        ]  # fmt: skip
        for title, values in sections:
            lines.append(f"- {title}:" + ("" if values else " none"))
            lines += [f"  - {value}" for value in values]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path
