"""Read-only P6 evidence for the web shell (Deploy tab); templates contain no evidence logic."""

from dataclasses import dataclass, field

from aise.adapters import LanguageAdapter
from aise.phases.deployment import (
    CompletedVerification,
    DeployExecutionError,
    DeploymentDiagnosis,
    DeploymentDrift,
    DeploymentPlan,
    DeploymentRun,
    MatrixRow,
    deployment_drift,
    load_deployment_plan,
    load_deployment_report,
)
from aise.phases.deployment.models import ComposeTarget, HostTarget, HttpProbe
from aise.phases.deployment.render import run_commands
from aise.phases.deployment.verify import artefacts_sha256, deployment_files
from aise.store import Workspace
from aise.workflow import GateError, Proposal

_STATUS_ORDER = {"mismatch": 0, "waived": 1, "consistent": 2, "not_applicable": 3}


@dataclass(frozen=True)
class NodeRow:
    node: str
    kind: str  # compose service, host scripts, client, external
    detail: str
    components: list[str]


@dataclass(frozen=True)
class ProbeRow:
    id: str
    request: str
    expect: str
    sources: str
    initial: str
    after_restart: str


@dataclass
class DeploymentView:
    state: str  # not_started, current, stale, failing, error
    plan: DeploymentPlan | None = None
    report: DeploymentRun | None = None
    problem: str | None = None
    nodes: list[NodeRow] = field(default_factory=list)
    matrix: list[MatrixRow] = field(default_factory=list)
    probes: list[ProbeRow] = field(default_factory=list)
    stages: list[dict[str, str]] = field(default_factory=list)
    diagnoses: list[DeploymentDiagnosis] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    drift: DeploymentDrift | None = None
    execution_error: DeployExecutionError | None = None
    image: str | None = None
    can_verify: bool = False
    can_regenerate: bool = False
    can_send_to_code: bool = False
    has_proposal: bool = False


def deployment_view(
    workspace: Workspace,
    adapter: LanguageAdapter,
    proposal: Proposal | None,
    *,
    busy: bool,
    can_revise: bool,
    code_can_revise: bool,
) -> DeploymentView:
    try:
        plan = load_deployment_plan(workspace)
        report = load_deployment_report(workspace)
    except GateError as exc:
        return DeploymentView(state="error", problem=str(exc))
    if plan is None:
        return DeploymentView(state="not_started", has_proposal=proposal is not None)
    files = deployment_files(workspace.root)
    view = DeploymentView(
        state="stale",
        plan=plan,
        report=report,
        files=sorted(files),
        commands=run_commands(plan),
        has_proposal=proposal is not None,
    )
    view.nodes = _nodes(plan)
    try:
        view.drift = deployment_drift(workspace, adapter)
    except (GateError, ValueError) as exc:
        view.problem = f"Drift check unavailable: {exc}"
    if report is not None:
        current = report.artefacts_sha256 == artefacts_sha256(files)
        in_sync = view.drift is None or view.drift.in_sync
        if report.status != "passed":
            view.state = "failing"
        elif current and in_sync:
            view.state = "current"
        view.matrix = sorted(report.matrix, key=lambda row: _STATUS_ORDER[row.status])
        view.diagnoses = list(report.diagnoses)
        view.errors = [f"{f.rule}: {f.message}" for f in report.findings if f.severity == "error"]
        view.warnings = [
            f"{f.rule}: {f.message}" for f in report.findings if f.severity == "warning"
        ]
        verification = report.verification
        if isinstance(verification, DeployExecutionError):
            view.execution_error = verification
        else:
            view.stages = _stages(verification)
            if verification.image is not None:
                megabytes = verification.image.size_bytes / 1_000_000
                view.image = f"{verification.image.tag} · {megabytes:.0f} MB"
        view.probes = _probes(plan, report)
    idle = not busy and proposal is None
    view.can_verify = idle and can_revise
    view.can_regenerate = idle and can_revise
    view.can_send_to_code = (
        idle and code_can_revise and any(d.code_request is not None for d in view.diagnoses)
    )
    return view


def _nodes(plan: DeploymentPlan) -> list[NodeRow]:
    rows = []
    for target in plan.targets:
        if isinstance(target, ComposeTarget):
            parts = [f"service {target.service}"]
            if target.port:
                parts.append(f"{target.protocol or 'http'} 127.0.0.1:{target.port}")
            parts += [f"volume {v.name} → {v.mount_path}" for v in target.volumes]
            parts += [f"secret {s.target}" for s in target.secrets]
            parts += [f"env {b.name} ({b.kind})" for b in target.env]
            kind = "compose " + target.role
        else:
            assert isinstance(target, HostTarget)
            parts = ["install.sh, run.sh, config.env.example"]
            parts += [f"env {b.name} ({b.kind})" for b in target.env]
            kind = "host"
        rows.append(NodeRow(target.node, kind, "; ".join(parts), list(target.components)))
    for role in plan.node_roles:
        rows.append(NodeRow(role.node, role.role, role.reason, []))
    return rows


def _stages(verification: CompletedVerification) -> list[dict[str, str]]:
    return [
        {
            "stage": stage.stage,
            "outcome": stage.outcome,
            "duration": f"{stage.duration_s:.1f}s",
            "detail": stage.detail,
            "output": stage.output_tail or "",
        }
        for stage in verification.stages
    ]


def _probes(plan: DeploymentPlan, report: DeploymentRun) -> list[ProbeRow]:
    results: dict[tuple[str, str], str] = {}
    verification = report.verification
    if isinstance(verification, CompletedVerification):
        for result in verification.probes:
            observed = result.status_code if result.status_code is not None else result.exit_code
            results[(result.probe_id, result.attempt)] = f"{result.outcome} ({observed})"
    rows = []
    for probe in plan.probes:
        if isinstance(probe, HttpProbe):
            request = f"GET {probe.path}"
            expect = "status " + ", ".join(str(s) for s in probe.expect_status)
        else:
            request = "run.sh " + " ".join(probe.args)
            expect = f"exit {probe.expect_exit}"
            if probe.stdout_contains:
                expect += f", prints {probe.stdout_contains!r}"
        sources = ", ".join(getattr(s, "ref", "developer") for s in probe.sources)
        rows.append(
            ProbeRow(
                id=probe.id,
                request=request,
                expect=expect,
                sources=sources,
                initial=results.get((probe.id, "initial"), "-"),
                after_restart=results.get((probe.id, "after_restart"), "-"),
            )
        )
    return rows
