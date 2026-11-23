"""Deterministic P6 checks: plan, artefacts (rendered or hand-edited), traces and the matrix.

Security rules are errors and never waivable. Every finding names its rule so the developer, the
reviewer and P7 can act on it.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

import yaml

from aise.adapters.python.templates import script_installer_run
from aise.phases.deployment.dockerfile import (
    ParsedDockerfile,
    UnverifiableDockerfileError,
    env_names,
    parse_dockerfile,
)
from aise.phases.deployment.inventory import (
    SECRET_WORDS,
    URL_SUFFIXES,
    DeploymentInventory,
    known_refs,
)
from aise.phases.deployment.models import (
    ArtifactSource,
    CliProbe,
    ComposeTarget,
    DeployFinding,
    DeployInputs,
    DeploymentPlan,
    DeveloperSource,
    EnvBinding,
    HostTarget,
    HttpProbe,
    MatrixRow,
    Source,
)
from aise.phases.deployment.render import (
    COMPOSE,
    CONFIG_EXAMPLE,
    DOCKERFILE,
    DOCKERIGNORE,
    ENV_EXAMPLE,
    HARDENING,
    INSTALL,
    METADATA_FILES,
    README,
    RUN,
    RUN_BLOCK_END,
    RUN_BLOCK_START,
    SECRETS_DIR,
)
from aise.store import Author, canonical_json_sha256
from aise.workflow import ConversationEntry

WAIVABLE = {"tls-not-provided", "external-not-exercised"}
ALLOWED_INSTRUCTIONS = {
    "FROM", "RUN", "COPY", "ENV", "WORKDIR", "USER", "EXPOSE", "CMD", "HEALTHCHECK", "LABEL",
}  # fmt: skip
ALLOWED_SERVICE_KEYS = {
    "build", "image", "ports", "environment", "volumes", "secrets", "user", "read_only",
    "tmpfs", "cap_drop", "security_opt", "mem_limit", "cpus", "pids_limit", "healthcheck",
    "depends_on", "restart",
}  # fmt: skip
FORBIDDEN_SERVICE_KEYS = {
    "privileged", "cap_add", "devices", "network_mode", "pid", "ipc", "uts", "userns_mode",
    "sysctls", "extra_hosts", "cgroup_parent", "volumes_from", "runtime", "device_cgroup_rules",
}  # fmt: skip
ALLOWED_TOP_KEYS = {"name", "services", "volumes", "secrets"}
_FROM = re.compile(r"^python:(?P<version>3\.[0-9]{1,2})-slim(@sha256:[0-9a-f]{64})?$")
_SECRET_INTERPOLATION = re.compile(r"^\$\{(?P<name>[A-Z_][A-Z0-9_]*):\?[^}]*\}$")
_TRACE = re.compile(r"@trace\s*->\s*(?P<ids>[^\n]*?)\s*(?:-->)?\s*$", re.MULTILINE)
_EXAMPLE_LINE = re.compile(r"^(?P<name>[A-Z_][A-Z0-9_]*)=(?P<value>.*)$")


def is_secret_name(name: str) -> bool:
    return any(word in name for word in SECRET_WORDS)


# --- plan checks ----------------------------------------------------------------------


def check_plan(
    plan: DeploymentPlan,
    inventory: DeploymentInventory,
    expected: DeployInputs,
    conversation: Sequence[ConversationEntry],
    developer: Author,
) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    design = inventory.design
    refs = known_refs(inventory)
    mapped: dict[str, int] = {}
    for target in plan.targets:
        mapped[target.node] = mapped.get(target.node, 0) + 1
    for role in plan.node_roles:
        mapped[role.node] = mapped.get(role.node, 0) + 1

    # 2/3: every node exactly once; targets match hosted components; client/external roles
    for design_node in design.nodes:
        ref = f"node:{design_node.name}"
        if mapped.get(ref, 0) != 1:
            findings.append(
                _error("node-unmapped", f"{ref} must map to exactly one target or role", ref)
            )
    for name in mapped:
        if name not in refs or not name.startswith("node:"):
            findings.append(_error("unknown-node", f"{name} is not a node of the design", name))
    for target in plan.targets:
        node = inventory.node(target.node.removeprefix("node:"))
        if node is None:
            continue
        hosted = sorted(f"component:{name}" for name in node.hosts)
        if sorted(target.components) != hosted:
            findings.append(
                _error(
                    "target-components",
                    f"{target.node} hosts {', '.join(hosted) or 'nothing'} in the design, but the "
                    f"plan deploys {', '.join(sorted(target.components))}",
                    target.node,
                )
            )
        if node.kind in ("browser", "external"):
            findings.append(
                _error("node-role", f"{target.node} is a {node.kind}; it never becomes a target")
            )
        if isinstance(target, HostTarget) and node.kind != "host":
            findings.append(_error("node-role", f"{target.node} is not a host node", target.node))
        if isinstance(target, ComposeTarget) and node.kind != "container":
            findings.append(
                _error("node-role", f"{target.node} is not a container node", target.node)
            )
    for role in plan.node_roles:
        node = inventory.node(role.node.removeprefix("node:"))
        if node is None:
            continue
        expected_role = {"browser": "client", "external": "external"}.get(node.kind)
        if expected_role != role.role:
            findings.append(
                _error(
                    "node-role",
                    f"{role.node} is a {node.kind} node; it cannot be a {role.role} role",
                    role.node,
                )
            )

    application = plan.application()
    app_node = inventory.application_node()
    if app_node is not None and application.node != f"node:{app_node.name}":
        findings.append(
            _error(
                "application-node",
                f"the application must run on node:{app_node.name}, not {application.node}",
                application.node,
            )
        )
    runtime = inventory.runtime
    waived = {(d.rule, d.subject) for d in plan.deviations}

    # 4/5/8: port, bind address, protocol, TLS
    if isinstance(application, ComposeTarget):
        if application.port != runtime.port:
            findings.append(
                _error(
                    "port-mismatch",
                    f"service {application.service} uses port {application.port}, the runtime "
                    f"contract says {runtime.port}",
                    application.node,
                )
            )
        findings += _bind_findings(runtime.entrypoint, runtime.port, application.node)
        if app_node is not None:
            design_protocol = inventory.protocol_of(app_node)
            tls_waived = ("tls-not-provided", application.node) in waived
            expected_protocol = (
                "http" if design_protocol == "https" and tls_waived else design_protocol
            )
            if application.protocol != expected_protocol:
                findings.append(
                    _error(
                        "protocol-mismatch",
                        f"the deployment diagram says {design_protocol or 'no inbound link'}, the "
                        f"plan serves {application.protocol or 'nothing'}"
                        + (" (TLS deviation accepted: expected http)" if tls_waived else ""),
                        application.node,
                    )
                )
            if design_protocol == "https" and not inventory.tls().complete and not tls_waived:
                findings.append(
                    DeployFinding(
                        rule="tls-not-provided",
                        severity="error",
                        message="the diagram says HTTPS but the entrypoint cannot terminate TLS "
                        "and no developer-accepted deviation exists",
                        subject=application.node,
                        waivable=True,
                    )
                )
        if application.protocol == "https":
            tls = inventory.tls()
            for secret in application.secrets:
                wanted = {"tls_certificate": tls.certificate, "tls_key": tls.key}.get(secret.kind)
                if secret.kind != "file" and wanted != secret.target:
                    findings.append(
                        _error(
                            "tls-path-mismatch",
                            f"secret {secret.name} is mounted at {secret.target}, the entrypoint "
                            f"reads {wanted}",
                            application.node,
                        )
                    )
        for target in plan.targets:
            if isinstance(target, ComposeTarget):
                for secret in target.secrets:
                    if not secret.target.startswith(
                        SECRETS_DIR
                    ) or "/" in secret.target.removeprefix(SECRETS_DIR):
                        findings.append(
                            _error(
                                "secret-target",
                                f"secret {secret.name} must be mounted directly under "
                                f"{SECRETS_DIR}, not at {secret.target}",
                                target.node,
                            )
                        )

    # 6: environment bindings
    bindings = list(application.env)
    for name in runtime.required_env:
        matching = [b for b in bindings if b.name == name and b.required]
        if len(matching) != 1:
            findings.append(
                _error(
                    "required-env-binding",
                    f"{name} is required by the runtime contract and needs exactly one required "
                    "binding",
                )
            )
    externals = (
        [n for n, _ in inventory.outbound_links(app_node) if n.kind == "external"]
        if app_node is not None
        else []
    )
    for target in plan.targets:
        for binding in target.env:
            findings += _binding_findings(binding, inventory, bool(externals), target.node)

    # 7: data volumes for file-based databases
    findings += _volume_findings(plan, inventory)

    # 9: probes
    if isinstance(application, ComposeTarget) and not any(
        isinstance(p, HttpProbe) for p in plan.probes
    ):
        findings.append(_error("probe-missing", "a web target needs at least one HTTP probe"))
    if isinstance(application, HostTarget) and not any(
        isinstance(p, CliProbe) for p in plan.probes
    ):
        findings.append(_error("probe-missing", "a host target needs at least one CLI probe"))
    routes = {route.path for route in inventory.facts.get_routes}
    for probe in plan.probes:
        if isinstance(probe, HttpProbe) and probe.path != "/" and probe.path not in routes:
            findings.append(
                DeployFinding(
                    rule="probe-route-unknown",
                    severity="warning",
                    message=f"{probe.id} requests {probe.path}, which is not a literal GET route "
                    "of the source",
                )
            )
        findings += _source_findings(probe.sources, refs, conversation, developer, probe.id)

    # 10: deviations
    for deviation in plan.deviations:
        if deviation.subject not in refs:
            findings.append(
                _error("deviation-subject", f"deviation subject {deviation.subject} is unknown")
            )
        findings += _source_findings(
            [deviation.approval], refs, conversation, developer, deviation.rule
        )

    # 11: inputs
    if plan.inputs != expected:
        findings.append(
            _error(
                "stale-inputs",
                "the plan was made for other requirements/design/code than the current approved "
                "ones; regenerate the deployment",
            )
        )
    if plan.package != inventory.package:
        findings.append(_error("package", f"plan package {plan.package} != {inventory.package}"))
    return findings


def _bind_findings(entrypoint: Sequence[str], port: int | None, node: str) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    binds = []
    for index, argument in enumerate(entrypoint):
        if argument in ("--bind", "-b") and index + 1 < len(entrypoint):
            binds.append(entrypoint[index + 1])
        elif argument.startswith("--bind="):
            binds.append(argument.split("=", 1)[1])
    host = _option_value(entrypoint, "--host")
    bind_port = _option_value(entrypoint, "--port")
    if host is not None:
        binds.append(f"{host}:{bind_port or port}")
    for bind in binds:
        address, _, value = bind.rpartition(":")
        if address in ("127.0.0.1", "localhost"):
            findings.append(
                _error(
                    "bind-loopback",
                    f"the entrypoint binds {bind}; inside a container the application must "
                    "listen on 0.0.0.0 to be reachable",
                    node,
                )
            )
        if value.isdigit() and port is not None and int(value) != port:
            findings.append(
                _error("port-mismatch", f"the entrypoint binds {bind}, the port is {port}", node)
            )
    return findings


def _option_value(arguments: Sequence[str], name: str) -> str | None:
    for index, argument in enumerate(arguments):
        if argument == name and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith(name + "="):
            return argument.split("=", 1)[1]
    return None


def _binding_findings(
    binding: EnvBinding, inventory: DeploymentInventory, has_external: bool, node: str
) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    name = binding.name
    if binding.required and name not in inventory.runtime.required_env:
        findings.append(
            _error("env-required", f"{name} is marked required but the runtime does not need it")
        )
    observed = binding.origin == "code_observed" or not binding.required
    if observed and binding.origin != "catalog_wiring" and not inventory.facts.reads(name):
        findings.append(
            _error("env-unread", f"{name} is bound but the source never reads it", node)
        )
    if is_secret_name(name) and binding.kind != "secret":
        findings.append(
            _error("env-secret-kind", f"{name} looks like a secret and must be a secret binding")
        )
    if name.endswith(URL_SUFFIXES) and has_external and binding.kind == "config":
        findings.append(
            _error("env-url-kind", f"{name} reaches an external system and must be a url binding")
        )
    if binding.kind == "config" and binding.required and not binding.value:
        findings.append(
            _error("env-config-value", f"required config {name} needs a non-secret value")
        )
    return findings


def _volume_findings(plan: DeploymentPlan, inventory: DeploymentInventory) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    application = plan.application()
    volumes = (
        application.volumes if isinstance(application, ComposeTarget) else application.data_dirs
    )
    app_node = inventory.application_node()
    if app_node is None:
        return findings
    file_databases = [
        c
        for c in inventory.hosted(app_node)
        if c.kind == "database" and "sqlite" in c.technology.lower()
    ]
    for database in file_databases:
        ref = f"component:{database.name}"
        matching = [v for v in volumes if v.component == ref]
        if len(matching) != 1:
            findings.append(
                _error(
                    "volume-missing",
                    f"{ref} stores its data in a file and needs exactly one data volume",
                    ref,
                )
            )
    bindings = {b.name: b for b in application.env}
    for volume in volumes:
        used_by_literal = any(
            literal == volume.mount_path or literal.startswith(volume.mount_path + "/")
            for literal in inventory.facts.path_literals
        )
        used_by_env = any(
            inventory.facts.reads(name)
            and name in bindings
            and (bindings[name].value or "").startswith(volume.mount_path)
            for name in volume.via_env
        )
        if not (used_by_literal or used_by_env):
            findings.append(
                _error(
                    "volume-path-unused",
                    f"volume {volume.name} is mounted at {volume.mount_path}, but the code never "
                    "writes there (no path literal, no env binding pointing there)",
                    volume.component,
                )
            )
    return findings


def _source_findings(
    sources: Sequence[Source],
    refs: set[str],
    conversation: Sequence[ConversationEntry],
    developer: Author,
    subject: str,
) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    for source in sources:
        if isinstance(source, ArtifactSource):
            if source.ref not in refs:
                findings.append(
                    _error("source-unknown", f"{subject}: source {source.ref} is not in the design")
                )
        else:
            findings += developer_source_findings(source, conversation, developer, subject)
    return findings


def developer_source_findings(
    source: DeveloperSource,
    conversation: Sequence[ConversationEntry],
    developer: Author,
    subject: str,
) -> list[DeployFinding]:
    """The P5 provenance rules: exact entry, authored by the developer, hash and excerpt."""
    if source.entry_index >= len(conversation):
        return [_error("developer-source-index", f"{subject}: conversation entry missing")]
    entry = conversation[source.entry_index]
    findings = []
    if entry.role != "user" or entry.author != developer.name:
        findings.append(
            _error("developer-source-author", f"{subject}: entry is not the developer's")
        )
    if canonical_json_sha256(entry) != source.entry_sha256:
        findings.append(_error("developer-source-hash", f"{subject}: entry hash does not match"))
    if source.excerpt not in entry.content:
        findings.append(
            _error("developer-source-excerpt", f"{subject}: excerpt is not in the entry verbatim")
        )
    return findings


# --- artefact checks (rendered or hand-edited) ----------------------------------------


def check_artifacts(
    plan: DeploymentPlan,
    inventory: DeploymentInventory,
    files: Mapping[str, str],
    rendered: Mapping[str, str],
) -> list[DeployFinding]:
    """Check deployment files against the plan; `rendered` is `render_artifacts(plan, ...)`."""
    findings: list[DeployFinding] = []
    present = {path for path in files if path not in METADATA_FILES}
    for path in sorted(set(rendered) - present):
        findings.append(_error("missing-file", f"{path} is missing", path=path))
    for path in sorted(present - set(rendered)):
        findings.append(
            DeployFinding(
                rule="unexpected-file",
                severity="warning",
                message=f"{path} is not part of the plan; it is not used by the deployment",
                path=path,
            )
        )
    application = plan.application()
    if DOCKERFILE in files and isinstance(application, ComposeTarget):
        findings += check_dockerfile(files[DOCKERFILE], application, inventory)
    if COMPOSE in files:
        findings += check_compose(files[COMPOSE], plan)
    for path in (INSTALL, RUN, DOCKERIGNORE):
        if path in files and path in rendered and files[path] != rendered[path]:
            findings.append(
                _error(
                    "unverifiable-hand-edit",
                    f"{path} differs from what the plan renders; aise does not execute "
                    "hand-edited scripts. Re-render from the plan or change the plan.",
                    path=path,
                )
            )
    for path in (ENV_EXAMPLE, CONFIG_EXAMPLE):
        if path in files:
            findings += _example_findings(files[path], plan, path)
    if README in files and (
        RUN_BLOCK_START not in files[README] or RUN_BLOCK_END not in files[README]
    ):
        findings.append(
            DeployFinding(
                rule="readme-run-block",
                severity="warning",
                message="deploy/README.md lost its generated run-command block",
                path=README,
            )
        )
    findings += check_traces(plan, inventory, files)
    return findings


def check_dockerfile(
    text: str, target: ComposeTarget, inventory: DeploymentInventory
) -> list[DeployFinding]:
    try:
        parsed = parse_dockerfile(text)
    except UnverifiableDockerfileError as exc:
        return [_error("unverifiable-dockerfile", str(exc), path=DOCKERFILE)]
    runtime = inventory.runtime
    findings: list[DeployFinding] = []

    def bad(rule: str, message: str) -> None:
        findings.append(_error(rule, message, path=DOCKERFILE))

    froms = parsed.all("FROM")
    if len(froms) != 1:
        bad("dockerfile-from", "exactly one FROM is allowed (no multi-stage builds)")
    elif not (match := _FROM.fullmatch(froms[0].raw)) or match["version"] != runtime.python:
        bad("dockerfile-from", f"FROM must be python:{runtime.python}-slim, not {froms[0].raw}")
    for instruction in parsed.instructions:
        if instruction.name not in ALLOWED_INSTRUCTIONS:
            bad(
                "dockerfile-instruction",
                f"line {instruction.line}: {instruction.name} is not allowed",
            )
    allowed_runs = _allowed_runs(target, runtime)
    for run in parsed.all("RUN"):
        if run.exec_form is None or run.exec_form not in allowed_runs:
            bad(
                "dockerfile-run",
                f"line {run.line}: only the rendered RUN instructions are allowed "
                "(dependency install, runtime user, script wrappers, data directories)",
            )
    for copy in parsed.all("COPY"):
        if copy.raw not in ("src/ ./src/", "pyproject.toml ./pyproject.toml"):
            bad("dockerfile-copy", f"line {copy.line}: COPY may only copy src/ and pyproject.toml")
    for env in parsed.all("ENV"):
        for name in env_names(env):
            if is_secret_name(name):
                bad("dockerfile-secret", f"line {env.line}: {name} must never be baked in")
    users = parsed.all("USER")
    cmd = parsed.first("CMD")
    if not users or users[-1].raw in ("root", "0", "0:0"):
        bad("dockerfile-user", "a non-root USER must be set before CMD")
    elif cmd is not None and users[-1].line > cmd.line:
        bad("dockerfile-user", "USER must come before CMD")
    if cmd is None or cmd.exec_form != runtime.entrypoint:
        bad("dockerfile-cmd", f"CMD must be the runtime entrypoint {runtime.entrypoint}")
    exposed = [e.raw for e in parsed.all("EXPOSE")]
    if runtime.port is not None and exposed != [str(runtime.port)]:
        bad("dockerfile-expose", f"EXPOSE must be exactly {runtime.port}")
    if runtime.port is None and exposed:
        bad("dockerfile-expose", "EXPOSE without a runtime port")
    for health in parsed.all("HEALTHCHECK"):
        if not health.raw.startswith("CMD ["):
            bad("dockerfile-healthcheck", "HEALTHCHECK must use CMD in exec form")
    return findings


def _allowed_runs(target: ComposeTarget, runtime: Any) -> list[list[str]]:
    runs = [["useradd", "--create-home", "--uid", "1000", "app"]]
    if runtime.dependencies:
        runs.append(["pip", "install", "--no-cache-dir", *runtime.dependencies])
    if runtime.scripts:
        runs.append(script_installer_run(runtime.scripts))
    if target.volumes:
        runs.append(
            ["install", "-d", "-o", "app", "-g", "app", *[v.mount_path for v in target.volumes]]
        )
    return runs


def parse_compose(text: str) -> dict[str, Any]:
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        raise ValueError("docker-compose.yml is not a mapping")
    return document


def check_compose(text: str, plan: DeploymentPlan) -> list[DeployFinding]:
    findings: list[DeployFinding] = []

    def bad(rule: str, message: str) -> None:
        findings.append(_error(rule, message, path=COMPOSE))

    try:
        document = parse_compose(text)
    except (yaml.YAMLError, ValueError) as exc:
        return [_error("compose-invalid", f"cannot parse docker-compose.yml: {exc}", path=COMPOSE)]
    for key in document:
        if key not in ALLOWED_TOP_KEYS:
            bad("compose-forbidden", f"top-level {key!r} is not allowed")
    services = document.get("services")
    if not isinstance(services, dict):
        return [*findings, _error("compose-invalid", "services are missing", path=COMPOSE)]
    targets = {t.service: t for t in plan.targets if isinstance(t, ComposeTarget)}
    if set(services) != set(targets):
        bad(
            "compose-services",
            f"services {sorted(services)} do not match the plan {sorted(targets)}",
        )
    declared_volumes = document.get("volumes") or {}
    declared_secrets = document.get("secrets") or {}
    if not isinstance(declared_volumes, dict) or not isinstance(declared_secrets, dict):
        bad("compose-invalid", "volumes and secrets must be mappings")
        declared_volumes, declared_secrets = {}, {}
    for name, definition in declared_volumes.items():
        if definition not in (None, {}):
            bad("compose-volume", f"volume {name} must be a plain named volume")
    for name, definition in declared_secrets.items():
        file = definition.get("file") if isinstance(definition, dict) else None
        if not (
            isinstance(file, str)
            and re.fullmatch(r"\./secrets/[A-Za-z0-9._-]+", file)
            and set(definition) == {"file"}
        ):
            bad("compose-secret", f"secret {name} must be a file under ./secrets/")

    for service_name, service in services.items():
        if not isinstance(service, dict):
            bad("compose-invalid", f"service {service_name} is not a mapping")
            continue
        for key in service:
            if key in FORBIDDEN_SERVICE_KEYS:
                bad("compose-forbidden", f"{service_name}: {key} is never allowed")
            elif key not in ALLOWED_SERVICE_KEYS:
                bad("compose-forbidden", f"{service_name}: {key} is not allowed")
        for option in service.get("security_opt") or []:
            if "unconfined" in str(option) or "seccomp" in str(option):
                bad("compose-forbidden", f"{service_name}: security_opt {option} is not allowed")
        for key, value in HARDENING.items():
            if key in ("mem_limit", "cpus", "pids_limit"):
                if key not in service:
                    bad("compose-hardening", f"{service_name}: {key} limit is missing")
            elif key == "tmpfs":
                if "/tmp" not in (service.get("tmpfs") or []):
                    bad("compose-hardening", f"{service_name}: /tmp must be a tmpfs")
            elif service.get(key) != value:
                bad("compose-hardening", f"{service_name}: {key} must be {value!r}")
        target = targets.get(service_name)
        if target is None:
            continue
        findings += _service_findings(
            service_name, service, target, declared_volumes, declared_secrets
        )
    return findings


def _service_findings(
    name: str,
    service: dict[str, Any],
    target: ComposeTarget,
    declared_volumes: dict[str, Any],
    declared_secrets: dict[str, Any],
) -> list[DeployFinding]:
    findings: list[DeployFinding] = []

    def bad(rule: str, message: str) -> None:
        findings.append(_error(rule, message, subject=target.node, path=COMPOSE))

    if target.role == "application":
        build = service.get("build")
        if build != {"context": "..", "dockerfile": "deploy/Dockerfile"} or "image" in service:
            bad("compose-build", f"{name} must build deploy/Dockerfile with context ..")
    elif service.get("image") != target.catalog_image or "build" in service:
        bad("compose-image", f"{name} must use exactly {target.catalog_image}")
    ports = service.get("ports") or []
    expected_ports = (
        [f"127.0.0.1:{target.port}:{target.port}"] if target.published and target.port else []
    )
    if ports != expected_ports:
        bad("compose-ports", f"{name} must publish exactly {expected_ports or 'no ports'}")
    volumes = service.get("volumes") or []
    expected_volumes = [f"{v.name}:{v.mount_path}" for v in target.volumes]
    for entry in volumes:
        source = str(entry).split(":", 1)[0] if isinstance(entry, str) else ""
        if (
            not isinstance(entry, str)
            or source.startswith((".", "/", "~"))
            or "docker.sock" in str(entry)
        ):
            bad("compose-bind-mount", f"{name}: bind mounts are not allowed ({entry})")
        elif source not in declared_volumes:
            bad("compose-volume", f"{name}: volume {source} is not declared")
    if sorted(str(v) for v in volumes) != sorted(expected_volumes):
        bad("compose-volumes", f"{name} must mount exactly {expected_volumes or 'no volumes'}")
    environment = service.get("environment") or {}
    if not isinstance(environment, dict):
        bad("compose-env", f"{name}: environment must be a mapping")
        environment = {}
    bindings = {b.name: b for b in target.env}
    if set(environment) != set(bindings):
        bad("compose-env", f"{name} environment must be exactly {sorted(bindings)}")
    for key, value in environment.items():
        binding = bindings.get(key)
        if binding is None:
            continue
        if binding.kind in ("secret", "url"):
            match = _SECRET_INTERPOLATION.fullmatch(str(value))
            if not match or match["name"] != key:
                bad("compose-secret-value", f"{key} must come from deploy/.env as ${{{key}:?...}}")
        elif str(value) != (binding.value or ""):
            bad("compose-env", f"{key} must be {binding.value!r}")
    secrets = service.get("secrets") or []
    expected_secrets = [
        {"source": s.name, "target": s.target.removeprefix(SECRETS_DIR)} for s in target.secrets
    ]
    if secrets != expected_secrets:
        bad("compose-secret", f"{name} must mount exactly the planned secrets")
    for secret in secrets:
        if isinstance(secret, dict) and secret.get("source") not in declared_secrets:
            bad("compose-secret", f"{name}: secret {secret.get('source')} is not declared")
    health = service.get("healthcheck")
    if isinstance(health, dict) and health.get("test") is not None:
        test = health["test"]
        if not (isinstance(test, list) and test and test[0] == "CMD"):
            bad("compose-healthcheck", f"{name}: healthcheck must use CMD in exec form")
    depends = service.get("depends_on") or {}
    if sorted(depends) != sorted(target.depends_on):
        bad("compose-depends", f"{name} must depend on exactly {target.depends_on}")
    return findings


def _example_findings(text: str, plan: DeploymentPlan, path: str) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    bindings = {b.name: b for t in plan.targets for b in t.env}
    seen: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _EXAMPLE_LINE.fullmatch(line.strip())
        if not match:
            findings.append(_error("env-example", f"{path}: malformed line {line!r}", path=path))
            continue
        seen[match["name"]] = match["value"]
    if set(seen) != set(bindings):
        findings.append(
            _error("env-example", f"{path} must list exactly {sorted(bindings)}", path=path)
        )
    for name, value in seen.items():
        binding = bindings.get(name)
        if binding is None:
            continue
        if binding.kind != "config" and value:
            findings.append(
                _error(
                    "secret-value",
                    f"{path} must not contain a value for {binding.kind} {name}",
                    path=path,
                )
            )
        if binding.kind == "config" and value != (binding.value or ""):
            findings.append(
                _error("env-example", f"{path}: {name} must be {binding.value!r}", path=path)
            )
    return findings


def file_trace_ids(text: str) -> list[str]:
    ids: list[str] = []
    for match in _TRACE.finditer(text):
        ids += [part.strip() for part in match["ids"].split(",") if part.strip()]
    return ids


def check_traces(
    plan: DeploymentPlan, inventory: DeploymentInventory, files: Mapping[str, str]
) -> list[DeployFinding]:
    findings: list[DeployFinding] = []
    refs = known_refs(inventory)
    tagged: set[str] = set()
    for path, text in sorted(files.items()):
        if path in METADATA_FILES:
            continue
        ids = file_trace_ids(text)
        if not ids:
            findings.append(_error("trace-missing", f"{path} has no @trace tag", path=path))
        for identifier in ids:
            if identifier not in refs:
                findings.append(
                    _error("trace-dangling", f"{path} traces to unknown {identifier}", path=path)
                )
        tagged |= set(ids)
    for target in plan.targets:
        for reference in [target.node, *target.components]:
            if reference not in tagged:
                findings.append(
                    _error(
                        "trace-unreached",
                        f"{reference} reaches no deployment artefact through trace tags",
                        reference,
                    )
                )
    return findings


# --- consistency matrix ----------------------------------------------------------------


def consistency_matrix(
    plan: DeploymentPlan,
    inventory: DeploymentInventory,
    files: Mapping[str, str],
    findings: Sequence[DeployFinding],
) -> list[MatrixRow]:
    """Design ↔ runtime contract ↔ artefact, one row per deployment fact."""
    rows: list[MatrixRow] = []
    by_rule = {f.rule for f in findings if f.severity == "error"}
    waived = {d.rule for d in plan.deviations}
    compose: dict[str, Any] = {}
    if COMPOSE in files:
        try:
            compose = parse_compose(files[COMPOSE]).get("services") or {}
        except (yaml.YAMLError, ValueError):
            compose = {}
    dockerfile: ParsedDockerfile | None = None
    if DOCKERFILE in files:
        try:
            dockerfile = parse_dockerfile(files[DOCKERFILE])
        except UnverifiableDockerfileError:
            dockerfile = None
    runtime = inventory.runtime

    def row(
        aspect: Any,
        subject: str,
        design: str | None,
        runtime_value: str | None,
        artefact: str | None,
        rules: Sequence[str],
        expect_equal: bool = True,
    ) -> None:
        hit = next((rule for rule in rules if rule in by_rule), None)
        waived_rule = next((rule for rule in rules if rule in waived), None)
        if hit:
            status = "mismatch"
        elif waived_rule:
            status = "waived"
        elif design is None and runtime_value is None and artefact is None:
            status = "not_applicable"
        elif (
            expect_equal
            and runtime_value is not None
            and artefact is not None
            and (runtime_value != artefact)
        ):
            status = "mismatch"
        else:
            status = "consistent"
        rows.append(
            MatrixRow(
                aspect=aspect,
                subject=subject,
                design=design,
                runtime=runtime_value,
                artefact=artefact,
                status=status,
                finding_rule=hit or waived_rule,
            )
        )

    for target in plan.targets:
        if isinstance(target, ComposeTarget):
            present = "service " + target.service if target.service in compose else None
            row("service", target.node, target.node, None, present, ["compose-services"])
        else:
            present = "run.sh" if RUN in files else None
            row("service", target.node, target.node, None, present, ["missing-file"])
    application = plan.application()
    app_node = inventory.application_node()
    if isinstance(application, ComposeTarget):
        service = compose.get(application.service) or {}
        ports = service.get("ports") or []
        port_artefact = ports[0].rsplit(":", 1)[-1] if ports else None
        inbound = (
            ", ".join(f"{n.name} ({label})" for n, label in inventory.inbound_links(app_node))
            if app_node
            else None
        )
        row(
            "port",
            application.service,
            inbound or None,
            str(runtime.port) if runtime.port else None,
            port_artefact,
            ["port-mismatch", "port-missing", "compose-ports", "bind-loopback"],
        )
        design_protocol = inventory.protocol_of(app_node) if app_node else None
        row(
            "protocol",
            application.service,
            design_protocol,
            "https" if inventory.tls().complete else ("http" if runtime.port else None),
            application.protocol,
            ["protocol-mismatch", "tls-not-provided", "tls-path-mismatch"],
            expect_equal=False,
        )
        for volume in application.volumes:
            mounted = [
                v for v in service.get("volumes") or [] if str(v).startswith(volume.name + ":")
            ]
            row(
                "volume",
                volume.component,
                volume.component,
                volume.mount_path,
                str(mounted[0]).split(":", 1)[1] if mounted else None,
                ["volume-missing", "volume-path-unused", "compose-volumes"],
            )
        for secret in application.secrets:
            row(
                "secret",
                secret.name,
                f"{design_protocol or 'tls'} link",
                secret.target,
                secret.target if service.get("secrets") else None,
                ["compose-secret", "tls-path-mismatch", "secret-target"],
            )
        cmd = dockerfile.first("CMD") if dockerfile else None
        row(
            "entrypoint",
            application.service,
            None,
            " ".join(runtime.entrypoint),
            " ".join(cmd.exec_form) if cmd and cmd.exec_form else None,
            ["dockerfile-cmd", "entrypoint-unresolvable"],
        )
        installs = [
            r.exec_form[3:]
            for r in (dockerfile.all("RUN") if dockerfile else [])
            if r.exec_form and r.exec_form[:3] == ["pip", "install", "--no-cache-dir"]
        ]
        row(
            "dependency",
            application.service,
            None,
            ", ".join(runtime.dependencies) or None,
            ", ".join(installs[0]) if installs else None,
            ["dockerfile-run"],
        )
        environment = service.get("environment") or {}
    else:
        environment = {}
        run_text = files.get(RUN, "")
        row(
            "entrypoint",
            application.node,
            None,
            " ".join(runtime.entrypoint),
            "run.sh exec" if "exec " in run_text else None,
            ["unverifiable-hand-edit", "entrypoint-unresolvable"],
            expect_equal=False,
        )
        row(
            "dependency",
            application.node,
            None,
            ", ".join(runtime.dependencies) or None,
            "install.sh" if INSTALL in files and runtime.dependencies else None,
            ["unverifiable-hand-edit"],
            expect_equal=False,
        )
        for volume in application.data_dirs:
            row(
                "volume",
                volume.component,
                volume.component,
                volume.mount_path,
                volume.mount_path,
                [],
            )
    for binding in application.env:
        value = environment.get(binding.name) if environment else None
        if isinstance(application, HostTarget):
            value = binding.name if binding.name in files.get(CONFIG_EXAMPLE, "") else None
        shown = (
            binding.value
            if binding.kind == "config"
            else (f"from deploy/.env ({binding.kind})" if value else None)
        )
        row(
            "env",
            binding.name,
            ", ".join(s.ref for s in binding.sources if isinstance(s, ArtifactSource)) or None,
            "required" if binding.required else "code reads it",
            shown,
            ["required-env-binding", "env-unread", "compose-env", "compose-secret-value"],
            expect_equal=False,
        )
    tagged: dict[str, list[str]] = {}
    for path, text in files.items():
        for identifier in file_trace_ids(text):
            tagged.setdefault(identifier, []).append(path.removeprefix("deploy/"))
    for target in plan.targets:
        for reference in target.components:
            paths = sorted(tagged.get(reference, []))
            row(
                "trace",
                reference,
                target.node,
                None,
                ", ".join(paths) if paths else None,
                ["trace-unreached", "trace-dangling"],
            )
    return rows


def _error(
    rule: str, message: str, subject: str | None = None, path: str | None = None
) -> DeployFinding:
    return DeployFinding(
        rule=rule,
        severity="error",
        message=message,
        subject=subject,
        path=path,
        waivable=rule in WAIVABLE,
    )


def has_errors(findings: Sequence[DeployFinding], waived: Sequence[str] = ()) -> bool:
    return any(f.severity == "error" and f.rule not in waived for f in findings)


def dumps(findings: Sequence[DeployFinding]) -> str:
    return json.dumps([f.model_dump(mode="json") for f in findings], indent=2)
