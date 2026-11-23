"""P6 deployment: public plan, evidence and drift contracts (see SPEC-deployment.md)."""

from aise.phases.deployment.agent import (
    REGENERATE_INSTRUCTION,
    VERIFY_INSTRUCTION,
    DeploymentAgent,
    deploy_inputs,
    load_deployment_plan,
    load_deployment_report,
)
from aise.phases.deployment.checks import check_artifacts, check_plan, consistency_matrix
from aise.phases.deployment.dockerfile import ParsedDockerfile, parse_dockerfile
from aise.phases.deployment.drift import deployment_drift
from aise.phases.deployment.inventory import (
    DeploymentInventory,
    baseline_plan,
    build_inventory,
    prerender_findings,
)
from aise.phases.deployment.models import (
    AcceptedDeviation,
    CompletedVerification,
    DeployExecutionError,
    DeployFinding,
    DeployInputs,
    DeploymentCodeRequest,
    DeploymentDiagnosis,
    DeploymentDrift,
    DeploymentPlan,
    DeploymentRun,
    DriftItem,
    MatrixRow,
)
from aise.phases.deployment.render import render_artifacts, render_plan, render_report

__all__ = [
    "REGENERATE_INSTRUCTION",
    "VERIFY_INSTRUCTION",
    "AcceptedDeviation",
    "CompletedVerification",
    "DeployExecutionError",
    "DeployFinding",
    "DeployInputs",
    "DeploymentAgent",
    "DeploymentCodeRequest",
    "DeploymentDiagnosis",
    "DeploymentDrift",
    "DeploymentInventory",
    "DeploymentPlan",
    "DeploymentRun",
    "DriftItem",
    "MatrixRow",
    "ParsedDockerfile",
    "baseline_plan",
    "build_inventory",
    "check_artifacts",
    "check_plan",
    "consistency_matrix",
    "deploy_inputs",
    "deployment_drift",
    "load_deployment_plan",
    "load_deployment_report",
    "parse_dockerfile",
    "prerender_findings",
    "render_artifacts",
    "render_plan",
    "render_report",
]
