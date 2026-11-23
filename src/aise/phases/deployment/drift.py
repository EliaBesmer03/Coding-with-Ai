"""Deployment drift for P7: pure and cheap (no model, no Docker), it changes nothing.

Layers: `design_plan` (the deployment diagram or requirements changed since the plan),
`runtime_plan` (the runtime contract or code changed), `plan_files` (files differ from what the
plan renders: hand edits) and `evidence` (the latest verification no longer matches the files or
inputs, or did not pass). Every item names repair options; P7 decides with the developer.
"""

import yaml

from aise.adapters import LanguageAdapter
from aise.phases.codegen import load_plan, load_runtime
from aise.phases.deployment.agent import (
    deploy_inputs,
    load_deployment_plan,
    load_deployment_report,
    trace_extra,
)
from aise.phases.deployment.checks import check_artifacts, check_plan, parse_compose
from aise.phases.deployment.dockerfile import UnverifiableDockerfileError, parse_dockerfile
from aise.phases.deployment.inventory import (
    DeploymentInventory,
    baseline_plan,
    build_inventory,
    prerender_findings,
)
from aise.phases.deployment.models import (
    ComposeTarget,
    DeploymentDrift,
    DeploymentPlan,
    DriftItem,
    DriftLayer,
    HostTarget,
    RepairOption,
)
from aise.phases.deployment.render import COMPOSE, DOCKERFILE, render_artifacts
from aise.phases.deployment.verify import artefacts_sha256, deployment_files
from aise.phases.design.model import DesignModelError, load_model
from aise.store import Author, FingerprintError, Workspace
from aise.store.errors import StoreError
from aise.workflow import GateError

_ADOPTABLE = {COMPOSE, DOCKERFILE}
DRIFT_AUTHOR = Author(kind="developer", name="drift-check")


def deployment_drift(workspace: Workspace, adapter: LanguageAdapter) -> DeploymentDrift:
    items: list[DriftItem] = []
    try:
        plan = load_deployment_plan(workspace)
    except GateError as exc:
        return _drift([_item("plan_files", "deploy/aise-deploy-plan.json", str(exc))])
    files = deployment_files(workspace.root)
    if plan is None:
        if files:
            items.append(
                _item(
                    "plan_files",
                    "deploy/",
                    "deployment files exist that no deployment plan produced",
                    ["regenerate_deployment"],
                )
            )
        return _drift(items)

    try:
        requirements = workspace.requirements()
        design = load_model(workspace)
        code_plan = load_plan(workspace)
        runtime = load_runtime(workspace)
        current = deploy_inputs(workspace, code_plan)
    except (DesignModelError, ValueError, StoreError, FingerprintError, GateError) as exc:
        return _drift([_item("runtime_plan", "inputs", f"approved inputs unreadable: {exc}")])
    if design is None:
        return _drift([_item("design_plan", "design", "the design model is missing")])

    source = {path: workspace.read(path) for path in workspace.files() if path.startswith("src/")}
    facts = adapter.deployment_facts(source)
    inventory = build_inventory(
        requirements, design, runtime, code_plan, facts, current, list(source)
    )

    # design ↔ plan
    if plan.inputs.design_sha256 != current.design_sha256:
        items += _topology_drift(plan, inventory, "design_plan")
        if not any(item.layer == "design_plan" for item in items):
            items.append(
                _item(
                    "design_plan",
                    "design",
                    "the design changed since the plan; the deployment topology is unaffected",
                    ["regenerate_deployment"],
                )
            )
    if plan.inputs.requirements_sha256 != current.requirements_sha256:
        items.append(
            _item(
                "design_plan",
                "requirements.md",
                "requirements changed since the plan; probes and README may be outdated",
                ["regenerate_deployment"],
            )
        )
    for finding in prerender_findings(inventory):
        if finding.severity == "error" and not any(
            d.rule == finding.rule and d.subject == finding.subject for d in plan.deviations
        ):
            items.append(
                _item(
                    "design_plan",
                    finding.subject or finding.rule,
                    f"{finding.rule}: {finding.message}"[:500],
                    ["change_design", "change_code"],
                )
            )

    # runtime contract / code ↔ plan
    runtime_changed = (
        plan.inputs.code_plan_sha256 != current.code_plan_sha256
        or plan.inputs.source_sha256 != current.source_sha256
    )
    if runtime_changed:
        before = {(i.layer, i.subject) for i in items}
        for item in _topology_drift(plan, inventory, "runtime_plan"):
            if ("design_plan", item.subject) not in before:
                items.append(item)
        if not any(item.layer == "runtime_plan" for item in items):
            items.append(
                _item(
                    "runtime_plan",
                    "src/",
                    "code or runtime contract changed since the plan; regenerate to keep the "
                    "deployment files in step",
                    ["regenerate_deployment"],
                )
            )

    # plan ↔ files (hand edits)
    texts = {path: data.decode(errors="replace") for path, data in files.items()}
    rendered = render_artifacts(plan, runtime, code_plan, adapter, trace_extra(inventory, plan))
    if not runtime_changed:
        for path in sorted(set(rendered) | set(texts)):
            if texts.get(path) == rendered.get(path):
                continue
            options: list[RepairOption] = ["regenerate_deployment"]
            if path not in texts:
                message = "the file is missing"
            elif path not in rendered:
                message = "the file is not part of the plan"
            else:
                message = "hand-edited: differs from what the plan renders"
                if path in _ADOPTABLE and _parseable(path, texts[path]):
                    options.append("adopt_hand_edit")
            items.append(_item("plan_files", path, message, options))
        security = [
            f
            for f in check_artifacts(plan, inventory, texts, rendered)
            if f.severity == "error" and f.rule.startswith(("compose-", "dockerfile-"))
        ]
        for finding in security[:10]:
            items.append(
                _item(
                    "plan_files",
                    finding.path or finding.rule,
                    f"{finding.rule}: {finding.message}"[:500],
                    ["regenerate_deployment"],
                )
            )

    # evidence
    report = None
    try:
        report = load_deployment_report(workspace)
    except GateError as exc:
        items.append(_item("evidence", "deploy/aise-deploy-report.json", str(exc)[:500]))
    if report is None:
        items.append(_item("evidence", "verification", "the deployment was never verified"))
    else:
        if report.artefacts_sha256 != artefacts_sha256(files):
            items.append(_item("evidence", report.id, "files changed since the last verification"))
        if report.inputs != current:
            items.append(_item("evidence", report.id, "inputs changed since the last verification"))
        if report.status != "passed":
            items.append(_item("evidence", report.id, f"the last verification {report.status}"))
    return _drift(_unique(items))


def _topology_drift(
    plan: DeploymentPlan, inventory: DeploymentInventory, layer: DriftLayer
) -> list[DriftItem]:
    """Compare the plan's topology with what the current design/runtime would produce."""
    try:
        fresh = baseline_plan(inventory)
    except ValueError as exc:
        return [_item(layer, "deployment view", str(exc)[:500], ["change_design", "change_code"])]
    items: list[DriftItem] = []
    old = {t.node: t for t in plan.targets}
    new = {t.node: t for t in fresh.targets}
    for node in sorted(set(old) | set(new)):
        if node not in new:
            items.append(_item(layer, node, "no longer in the deployment diagram"))
        elif node not in old:
            items.append(_item(layer, node, "new node in the deployment diagram"))
        else:
            items += _target_diff(layer, old[node], new[node])
    roles_old = {(r.node, r.role) for r in plan.node_roles}
    roles_new = {(r.node, r.role) for r in fresh.node_roles}
    for node, role in sorted(roles_old ^ roles_new):
        items.append(_item(layer, node, f"{role} role changed in the deployment diagram"))
    current = plan.model_copy(update={"inputs": inventory.inputs})
    checks = [
        f
        for f in check_plan(current, inventory, inventory.inputs, [], DRIFT_AUTHOR)
        if f.severity == "error" and not f.rule.startswith("developer-source")
    ]
    for finding in checks[:10]:
        message = f"{finding.rule}: {finding.message}"[:500]
        items.append(_item(layer, finding.subject or finding.rule, message))
    return items


def _target_diff(
    layer: DriftLayer, old: ComposeTarget | HostTarget, new: ComposeTarget | HostTarget
) -> list[DriftItem]:
    items: list[DriftItem] = []
    if type(old) is not type(new):
        return [_item(layer, old.node, f"node kind changed ({old.kind} → {new.kind})")]
    if sorted(old.components) != sorted(new.components):
        items.append(_item(layer, old.node, "hosted components changed"))
    if sorted(b.name for b in old.env) != sorted(b.name for b in new.env):
        items.append(_item(layer, old.node, "environment variables changed"))
    if isinstance(old, ComposeTarget) and isinstance(new, ComposeTarget):
        if old.port != new.port:
            items.append(_item(layer, old.node, f"port changed ({old.port} → {new.port})"))
        if old.protocol != new.protocol:
            change = f"protocol changed ({old.protocol} → {new.protocol})"
            items.append(_item(layer, old.node, change))
        if [v.mount_path for v in old.volumes] != [v.mount_path for v in new.volumes]:
            items.append(_item(layer, old.node, "data volumes changed"))
        if [s.target for s in old.secrets] != [s.target for s in new.secrets]:
            items.append(_item(layer, old.node, "TLS/secret files changed"))
    return items


def _parseable(path: str, text: str) -> bool:
    if path == DOCKERFILE:
        try:
            parse_dockerfile(text)
        except UnverifiableDockerfileError:
            return False
        return True
    try:
        parse_compose(text)
    except (yaml.YAMLError, ValueError):
        return False
    return True


def _item(
    layer: DriftLayer, subject: str, message: str, options: list[RepairOption] | None = None
) -> DriftItem:
    default: list[RepairOption] = (
        ["reverify"] if layer == "evidence" else ["regenerate_deployment", "change_design"]
    )
    return DriftItem(
        layer=layer,
        subject=subject[:512] or layer,
        message=message[:512] or layer,
        repair_options=options or default,
    )


def _unique(items: list[DriftItem]) -> list[DriftItem]:
    seen: set[tuple[str, str, str]] = set()
    result = []
    for item in items:
        key = (item.layer, item.subject, item.message)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result[:300]


def _drift(items: list[DriftItem]) -> DeploymentDrift:
    return DeploymentDrift(in_sync=not items, items=items)
