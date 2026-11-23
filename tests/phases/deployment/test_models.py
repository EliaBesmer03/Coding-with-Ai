"""Public P6 models: validation, safe values and status derivation."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from aise.phases.deployment.models import (
    ArtifactSource,
    CliProbe,
    CompletedVerification,
    ComposeTarget,
    DataVolume,
    DeployExecutionError,
    DeploymentDiagnosis,
    DeploymentDrift,
    DeploymentPlan,
    DeploymentRun,
    DriftItem,
    EnvBinding,
    HostTarget,
    HttpProbe,
    ProbeResult,
    SecretFile,
    StageResult,
    derive_status,
)
from tests.phases.deployment.conftest import INPUTS, plan_of

SRC = [ArtifactSource(ref="node:App")]
NOW = datetime(2026, 11, 23, tzinfo=UTC)


def stage(name: str, outcome: str = "passed") -> StageResult:
    return StageResult(stage=name, outcome=outcome, started_at=NOW, duration_s=1, detail="d")  # type: ignore[arg-type]


def test_showcase_plans_round_trip(case: str) -> None:
    plan = plan_of(case)
    assert DeploymentPlan.model_validate_json(plan.model_dump_json()) == plan


@pytest.mark.parametrize(
    "values",
    [
        {"name": "lower"},
        {"name": "A;rm"},
        {"kind": "secret", "value": "x"},
        {"kind": "url", "value": "https://x"},
        {"kind": "config", "value": "has space"},
        {"kind": "config", "value": "$(evil)"},
        {"sources": []},
    ],
)
def test_env_binding_rejects_unsafe_values(values: dict[str, object]) -> None:
    base = {
        "name": "A",
        "kind": "config",
        "required": False,
        "origin": "code_observed",
        "reason": "r",
        "sources": SRC,
    }
    with pytest.raises(ValidationError):
        EnvBinding.model_validate({**base, **values})


@pytest.mark.parametrize("path", ["relative", "/a/../b", "/a b", "/a;rm", "/a/$(x)"])
def test_paths_are_plain_absolute_posix(path: str) -> None:
    with pytest.raises(ValidationError):
        DataVolume(name="data", mount_path=path, component="component:Db")


@pytest.mark.parametrize("path", ["nope", "/a b", "/<script>", "/a?x=1"])
def test_probe_paths_are_safe(path: str) -> None:
    with pytest.raises(ValidationError):
        HttpProbe(id="P", service="app", path=path, expect_status=[200], sources=SRC)


def test_cli_probe_args_cannot_contain_newlines() -> None:
    with pytest.raises(ValidationError):
        CliProbe(id="P", args=["a\nb"], sources=SRC)


def _target(**update: object) -> dict[str, object]:
    return {
        "node": "node:App",
        "service": "app",
        "role": "application",
        "components": ["component:A"],
        **update,
    }


@pytest.mark.parametrize(
    "update",
    [
        {"published": True},  # no port
        {"catalog_image": "redis:7-alpine"},
        {"role": "catalog"},
        {"protocol": "https", "port": 1},
        {"service": "Bad_Name"},
    ],
)
def test_compose_target_rules(update: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ComposeTarget.model_validate(_target(**update))


def test_https_needs_certificate_and_key() -> None:
    secrets = [
        SecretFile(name="c", target="/run/secrets/c", kind="tls_certificate", sources=SRC),
        SecretFile(name="k", target="/run/secrets/k", kind="tls_key", sources=SRC),
    ]
    ComposeTarget.model_validate(_target(protocol="https", port=1, secrets=secrets))


def test_plan_rules() -> None:
    plan = plan_of("library-web")
    http = plan.probes[0]
    with pytest.raises(ValidationError, match="probe ids"):
        DeploymentPlan.model_validate({**plan.model_dump(), "probes": [http, http]})
    host = HostTarget(node="node:H", components=["component:A"])
    with pytest.raises(ValidationError, match="HTTP probes"):
        DeploymentPlan(package="p", inputs=INPUTS, targets=[host], probes=[http])
    cli = CliProbe(id="P", args=["--help"], sources=SRC)
    with pytest.raises(ValidationError, match="CLI probes"):
        DeploymentPlan.model_validate({**plan.model_dump(), "probes": [cli]})
    with pytest.raises(ValidationError, match="exactly one application"):
        DeploymentPlan.model_validate({**plan.model_dump(), "targets": [plan.targets[0]] * 2})
    with pytest.raises(ValidationError, match="unknown service"):
        DeploymentPlan.model_validate(
            {**plan.model_dump(), "probes": [http.model_copy(update={"service": "ghost"})]}
        )


def test_status_is_derived_from_evidence() -> None:
    ok = CompletedVerification(stages=[stage("start"), stage("teardown")])
    assert derive_status(ok) == "passed"
    no_teardown = CompletedVerification(stages=[stage("start")])
    assert derive_status(no_teardown) == "error"
    failed_probe = CompletedVerification(
        stages=[stage("probe"), stage("teardown")],
        probes=[ProbeResult(probe_id="P", attempt="initial", outcome="failed", elapsed_s=0)],
    )
    assert derive_status(failed_probe) == "failed"
    missing_file = CompletedVerification(
        stages=[stage("restart"), stage("teardown")], volume_checks={"data": False}
    )
    assert derive_status(missing_file) == "failed"
    timeout = CompletedVerification(stages=[stage("readiness", "timeout"), stage("teardown")])
    assert derive_status(timeout) == "timeout"
    error = DeployExecutionError(stage="daemon", error_type="X", message="m", recovery="r")
    assert derive_status(error) == "error"


def test_run_status_cannot_contradict_evidence() -> None:
    failed = CompletedVerification(stages=[stage("start", "failed"), stage("teardown")])
    with pytest.raises(ValidationError, match="contradicts"):
        DeploymentRun(
            id="RUN-1",
            trigger="initial",
            started_at=NOW,
            finished_at=NOW,
            inputs=INPUTS,
            plan_sha256="1" * 64,
            artefacts_sha256="2" * 64,
            source_commit_sha="3" * 40,
            verification=failed,
            status="passed",
        )


def test_code_request_only_for_code_owned_diagnosis() -> None:
    from aise.phases.deployment.models import DeploymentCodeRequest

    request = DeploymentCodeRequest(
        diagnosis_id="DG-1", source_sha256="1" * 64, instruction="fix", evidence=["e"]
    )
    with pytest.raises(ValidationError):
        DeploymentDiagnosis(
            id="DG-1",
            owner="deployment",
            explanation="x",
            evidence=["e"],
            action="a",
            code_request=request,
        )


def test_drift_in_sync_flag_matches_items() -> None:
    item = DriftItem(layer="evidence", subject="s", message="m", repair_options=["reverify"])
    DeploymentDrift(in_sync=True)
    DeploymentDrift(in_sync=False, items=[item])
    with pytest.raises(ValidationError):
        DeploymentDrift(in_sync=True, items=[item])
    with pytest.raises(ValidationError):
        DeploymentDrift(in_sync=False)
