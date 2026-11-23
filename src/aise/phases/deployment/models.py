"""P6 public contracts: deployment plan, findings, consistency matrix, evidence and drift.

Everything a model proposes is a typed plan field; validators keep values safe to render into
Dockerfile, YAML and shell (identifiers, env names, absolute POSIX paths, ports, probe paths).
"""

from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
GitSha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
EnvName = Annotated[str, StringConstraints(pattern=r"^[A-Z_][A-Z0-9_]{0,127}$")]


def _no_dot_segments(value: str) -> str:
    if any(part in (".", "..") for part in value.split("/")):
        raise ValueError("path must not contain '.' or '..' segments")
    return value


AbsPath = Annotated[
    str,
    StringConstraints(pattern=r"^/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$"),
    AfterValidator(_no_dot_segments),
]
ConfigValue = Annotated[
    str, StringConstraints(min_length=1, max_length=512, pattern=r"^[A-Za-z0-9._:/@+,=-]*$")
]
ProbePath = Annotated[str, StringConstraints(pattern=r"^/[A-Za-z0-9._~/-]{0,200}$")]
CliArg = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[^\x00\r\n]*$")]
Port = Annotated[int, Field(ge=1, le=65535)]
DesignRef = ShortText  # node:X, component:X, REQ/NFR/CON-n, UC-n, D-n

CATALOG_IMAGES = ("postgres:16-alpine", "redis:7-alpine")


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


class ArtifactSource(ContractModel):
    kind: Literal["artifact"] = "artifact"
    ref: DesignRef


class DeveloperSource(ContractModel):
    """An exact developer conversation entry (same provenance rules as P5)."""

    kind: Literal["developer"] = "developer"
    entry_index: int = Field(ge=0)
    entry_sha256: Sha256
    excerpt: ShortText


Source = Annotated[ArtifactSource | DeveloperSource, Field(discriminator="kind")]


class EnvBinding(ContractModel):
    name: EnvName
    kind: Literal["secret", "url", "config"]
    required: bool  # True for every RuntimeSpec.required_env name
    value: ConfigValue | None = None  # only for kind="config"; never for secret/url
    origin: Literal["runtime_required", "code_observed", "catalog_wiring"]
    reason: ShortText
    sources: list[Source] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _value_only_for_config(self) -> "EnvBinding":
        if self.kind != "config" and self.value is not None:
            raise ValueError(f"{self.name}: a {self.kind} binding never carries a value")
        return self


class DataVolume(ContractModel):
    name: Slug  # compose named volume / host data dir name
    mount_path: AbsPath  # /data
    component: DesignRef  # component:Database
    via_env: list[EnvName] = Field(default_factory=list, max_length=8)
    expect_file: (
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")] | None
    ) = None  # relative to mount_path, checked after start


class SecretFile(ContractModel):
    name: Slug  # tls-cert
    target: AbsPath  # /run/secrets/tls.crt
    kind: Literal["tls_certificate", "tls_key", "file"]
    sources: list[Source] = Field(min_length=1, max_length=8)


class ComposeTarget(ContractModel):
    kind: Literal["compose"] = "compose"
    node: DesignRef  # node:ApplicationContainer
    service: Slug
    role: Literal["application", "catalog"]
    catalog_image: Literal["postgres:16-alpine", "redis:7-alpine"] | None = None
    components: list[DesignRef] = Field(min_length=1, max_length=32)
    port: Port | None = None
    published: bool = False  # only 127.0.0.1:<port>:<port>
    protocol: Literal["http", "https"] | None = None
    env: list[EnvBinding] = Field(default_factory=list, max_length=64)
    volumes: list[DataVolume] = Field(default_factory=list, max_length=8)
    secrets: list[SecretFile] = Field(default_factory=list, max_length=8)
    depends_on: list[Slug] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _consistent(self) -> "ComposeTarget":
        if self.published and self.port is None:
            raise ValueError(f"{self.service}: a published target needs a port")
        if self.role == "application" and self.catalog_image is not None:
            raise ValueError(f"{self.service}: an application target has no catalog image")
        if self.role == "catalog" and self.catalog_image is None:
            raise ValueError(f"{self.service}: a catalog target needs a catalog image")
        if self.protocol == "https":
            kinds = {secret.kind for secret in self.secrets}
            if not {"tls_certificate", "tls_key"} <= kinds:
                raise ValueError(f"{self.service}: https needs tls_certificate and tls_key")
        _unique([b.name for b in self.env], f"{self.service} env")
        _unique([v.name for v in self.volumes], f"{self.service} volumes")
        _unique([s.name for s in self.secrets], f"{self.service} secrets")
        return self


class HostTarget(ContractModel):
    kind: Literal["host"] = "host"
    node: DesignRef
    components: list[DesignRef] = Field(min_length=1, max_length=32)
    env: list[EnvBinding] = Field(default_factory=list, max_length=64)
    data_dirs: list[DataVolume] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _consistent(self) -> "HostTarget":
        _unique([b.name for b in self.env], "host env")
        _unique([v.name for v in self.data_dirs], "host data_dirs")
        return self


Target = Annotated[ComposeTarget | HostTarget, Field(discriminator="kind")]


class NodeRole(ContractModel):
    """A design node that produces no deployment artefact."""

    node: DesignRef
    role: Literal["client", "external"]
    reason: ShortText


class HttpProbe(ContractModel):
    kind: Literal["http"] = "http"
    id: ShortText  # PRB-1, assigned by P6
    service: Slug
    path: ProbePath
    expect_status: list[Annotated[int, Field(ge=100, le=599)]] = Field(min_length=1, max_length=8)
    repeat_after_restart: bool = True
    sources: list[Source] = Field(min_length=1, max_length=8)


class CliProbe(ContractModel):
    kind: Literal["cli"] = "cli"
    id: ShortText
    args: list[CliArg] = Field(max_length=16)
    expect_exit: int = Field(default=0, ge=0, le=255)
    stdout_contains: ShortText | None = None
    sources: list[Source] = Field(min_length=1, max_length=8)


Probe = Annotated[HttpProbe | CliProbe, Field(discriminator="kind")]

WaivableRule = Literal["tls-not-provided", "external-not-exercised"]


class AcceptedDeviation(ContractModel):
    rule: WaivableRule
    subject: DesignRef
    approval: DeveloperSource
    note: ShortText


class DeployInputs(ContractModel):
    requirements_sha256: Sha256
    design_sha256: Sha256
    code_plan_sha256: Sha256
    source_sha256: Sha256


class DeploymentPlan(ContractModel):
    package: ShortText
    inputs: DeployInputs
    targets: list[Target] = Field(min_length=1, max_length=8)
    node_roles: list[NodeRole] = Field(default_factory=list, max_length=16)
    probes: list[Probe] = Field(min_length=1, max_length=16)
    deviations: list[AcceptedDeviation] = Field(default_factory=list, max_length=8)
    readme_notes: list[ShortText] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def _consistent(self) -> "DeploymentPlan":
        applications = [
            t for t in self.targets if isinstance(t, HostTarget) or t.role == "application"
        ]
        if len(applications) != 1:
            raise ValueError("a plan needs exactly one application target (compose or host)")
        services = [t.service for t in self.targets if isinstance(t, ComposeTarget)]
        _unique(services, "services")
        _unique([p.id for p in self.probes], "probe ids")
        _unique([t.node for t in self.targets] + [r.node for r in self.node_roles], "nodes")
        volumes = [
            v.name
            for t in self.targets
            for v in (t.volumes if isinstance(t, ComposeTarget) else t.data_dirs)
        ]
        _unique(volumes, "volume names")
        host = any(isinstance(t, HostTarget) for t in self.targets)
        for probe in self.probes:
            if isinstance(probe, HttpProbe):
                if host:
                    raise ValueError(f"{probe.id}: HTTP probes need a compose target")
                if probe.service not in services:
                    raise ValueError(f"{probe.id}: unknown service {probe.service}")
            elif not host:
                raise ValueError(f"{probe.id}: CLI probes need a host target")
        for target in self.targets:
            if isinstance(target, ComposeTarget):
                for dependency in target.depends_on:
                    if dependency not in services or dependency == target.service:
                        raise ValueError(f"{target.service}: bad depends_on {dependency}")
        return self

    def application(self) -> "ComposeTarget | HostTarget":
        return next(t for t in self.targets if isinstance(t, HostTarget) or t.role == "application")


class DeployFinding(ContractModel):
    rule: ShortText
    severity: Literal["error", "warning"]
    message: LongText
    subject: DesignRef | None = None
    path: ShortText | None = None
    waivable: bool = False


MatrixAspect = Literal[
    "service", "port", "protocol", "volume", "env", "secret", "entrypoint", "dependency", "trace"
]


class MatrixRow(ContractModel):
    """One line of the design ↔ runtime contract ↔ artefact consistency matrix."""

    aspect: MatrixAspect
    subject: ShortText
    design: ShortText | None
    runtime: ShortText | None
    artefact: ShortText | None
    status: Literal["consistent", "mismatch", "waived", "not_applicable"]
    finding_rule: ShortText | None = None


Stage = Literal[
    "validate",
    "image_build",
    "host_install",
    "compose_config",
    "start",
    "readiness",
    "probe",
    "restart",
    "teardown",
]
StageOutcome = Literal["passed", "failed", "error", "timeout", "skipped"]


class StageResult(ContractModel):
    stage: Stage
    outcome: StageOutcome
    started_at: datetime
    duration_s: float = Field(ge=0)
    detail: ShortText
    output_tail: str | None = Field(default=None, max_length=8_192)  # sanitized


class ProbeResult(ContractModel):
    probe_id: ShortText
    attempt: Literal["initial", "after_restart"]
    outcome: Literal["passed", "failed", "timeout", "error"]
    exit_code: int | None = None
    status_code: int | None = None
    elapsed_s: float = Field(ge=0)
    observed: str = Field(default="", max_length=512)  # sanitized excerpt


class BuiltImage(ContractModel):
    tag: ShortText
    image_id: Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
    base_image: ShortText
    base_digest: ShortText | None
    size_bytes: int = Field(ge=0)
    resolved_packages: list[ShortText] = Field(default_factory=list, max_length=300)


class CompletedVerification(ContractModel):
    kind: Literal["completed"] = "completed"
    stages: list[StageResult] = Field(min_length=1, max_length=16)
    probes: list[ProbeResult] = Field(default_factory=list, max_length=64)
    image: BuiltImage | None = None
    volume_checks: dict[str, bool] = Field(default_factory=dict)


ErrorStage = Literal[
    "daemon", "tooling", "image_build", "host_install", "compose_config", "start", "teardown"
]


class DeployExecutionError(ContractModel):
    kind: Literal["execution_error"] = "execution_error"
    stage: ErrorStage
    error_type: ShortText
    message: ShortText
    recovery: ShortText


Verification = Annotated[CompletedVerification | DeployExecutionError, Field(discriminator="kind")]


class DeploymentCodeRequest(ContractModel):
    diagnosis_id: ShortText
    source_sha256: Sha256
    instruction: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=32)
    design_refs: list[DesignRef] = Field(default_factory=list, max_length=32)


Owner = Literal["deployment", "code", "design", "environment", "unknown"]


class DeploymentDiagnosis(ContractModel):
    id: ShortText
    owner: Owner
    explanation: LongText
    evidence: list[ShortText] = Field(min_length=1, max_length=32)
    action: LongText
    blocking_ref: DesignRef | None = None
    code_request: DeploymentCodeRequest | None = None

    @model_validator(mode="after")
    def _code_request_only_for_code(self) -> "DeploymentDiagnosis":
        if self.code_request is not None and self.owner != "code":
            raise ValueError("only a code-owned diagnosis carries a code request")
        return self


RunStatus = Literal["passed", "failed", "error", "timeout"]


class DeploymentRun(ContractModel):
    id: ShortText  # assigned by trusted P6 code
    trigger: Literal["initial", "revision", "reverify", "regenerate"]
    started_at: datetime
    finished_at: datetime
    inputs: DeployInputs
    plan_sha256: Sha256
    artefacts_sha256: Sha256
    source_commit_sha: GitSha
    hand_edited: list[ShortText] = Field(default_factory=list, max_length=16)
    verification: Verification
    status: RunStatus  # derived, validated
    findings: list[DeployFinding] = Field(default_factory=list, max_length=300)
    matrix: list[MatrixRow] = Field(default_factory=list, max_length=300)
    diagnoses: list[DeploymentDiagnosis] = Field(default_factory=list, max_length=16)
    supersedes_report_sha256: Sha256 | None = None

    @model_validator(mode="after")
    def _status_matches_evidence(self) -> "DeploymentRun":
        expected = derive_status(self.verification)
        if self.status != expected:
            raise ValueError(f"run status {self.status!r} contradicts its evidence ({expected})")
        _unique([d.id for d in self.diagnoses], "diagnosis ids")
        return self


def derive_status(verification: CompletedVerification | DeployExecutionError) -> RunStatus:
    """The only way a run status is computed: any failure means not passed."""
    if isinstance(verification, DeployExecutionError):
        return "error"
    outcomes = [stage.outcome for stage in verification.stages]
    probes = [probe.outcome for probe in verification.probes]
    if "timeout" in outcomes or "timeout" in probes:
        return "timeout"
    if "error" in outcomes or "error" in probes:
        return "error"
    if "failed" in outcomes or "failed" in probes or not all(verification.volume_checks.values()):
        return "failed"
    if not any(stage.stage == "teardown" for stage in verification.stages):
        return "error"  # a run without recorded teardown is never a pass
    return "passed"


DriftLayer = Literal["design_plan", "runtime_plan", "plan_files", "evidence"]
RepairOption = Literal[
    "regenerate_deployment", "change_design", "change_code", "adopt_hand_edit", "reverify"
]


class DriftItem(ContractModel):
    layer: DriftLayer
    subject: ShortText
    message: ShortText
    repair_options: list[RepairOption] = Field(min_length=1)


class DeploymentDrift(ContractModel):
    in_sync: bool
    items: list[DriftItem] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _in_sync_means_no_items(self) -> "DeploymentDrift":
        if self.in_sync == bool(self.items):
            raise ValueError("in_sync must be true exactly when there are no drift items")
        return self


class DeploymentProposalPayload(ContractModel):
    """What a deployment revision proposal carries until the developer accepts it."""

    __test__: ClassVar[bool] = False
    plan: DeploymentPlan
    expected: dict[str, Sha256 | None]  # current deploy/** hashes (None: file absent)
    files: dict[str, str]  # candidate deploy/** contents
    removed: list[str] = Field(default_factory=list)
    explanation: LongText


def _unique(values: list[str], label: str) -> None:
    duplicates = sorted({value for value in values if values.count(value) > 1})
    if duplicates:
        raise ValueError(f"duplicate {label}: {', '.join(duplicates)}")
