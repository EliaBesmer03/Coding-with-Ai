"""Deterministic deployment inventory: what the approved design, runtime contract and source say.

`build_inventory` collects facts; `prerender_findings` turns design/runtime/code mismatches into
focused questions before any model call; `baseline_plan` derives the mechanical part of a plan
(topology, ports, env bindings, volumes, secrets, a minimal probe) that the planner then refines.
Code is evidence for paths, env names and routes; topology comes only from the design.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

from aise.adapters import DeploymentFacts, ProjectSpec
from aise.phases.codegen import CodePlan
from aise.phases.deployment.models import (
    CATALOG_IMAGES,
    ArtifactSource,
    CliProbe,
    ComposeTarget,
    DataVolume,
    DeployFinding,
    DeployInputs,
    DeploymentPlan,
    EnvBinding,
    HostTarget,
    HttpProbe,
    NodeRole,
    SecretFile,
    Target,
)
from aise.phases.design.model import Component, Decision, DesignModel, Node
from aise.store.requirements import RequirementsDoc

PYTHON_KINDS = {"service", "library", "cli", "ui"}
TLS_WORDS = re.compile(r"\b(https|tls|ssl|wss)\b", re.IGNORECASE)
SECRET_WORDS = ("SECRET", "KEY", "TOKEN", "PASSWORD", "CREDENTIAL")
URL_SUFFIXES = ("_URL", "_URI", "_ENDPOINT")
CatalogImage = Literal["postgres:16-alpine", "redis:7-alpine"]
CATALOG: dict[str, CatalogImage] = {"postgres": "postgres:16-alpine", "redis": "redis:7-alpine"}
CATALOG_PORTS = {"postgres:16-alpine": 5432, "redis:7-alpine": 6379}
FILE_DATABASES = ("sqlite",)
# executables a declared dependency provides (entrypoint[0] → distribution name)
DEPENDENCY_EXECUTABLES = {
    "gunicorn": "gunicorn",
    "uvicorn": "uvicorn",
    "hypercorn": "hypercorn",
    "waitress-serve": "waitress",
    "flask": "flask",
    "streamlit": "streamlit",
}
CERT_OPTIONS = ("--certfile", "--ssl-certfile")
KEY_OPTIONS = ("--keyfile", "--ssl-keyfile")
SUCCESS_STATUSES = [200, 204, 301, 302, 303, 307, 308]
DEFAULT_DATA_PATH = "/data"


@dataclass(frozen=True)
class TlsEvidence:
    certificate: str | None
    key: str | None

    @property
    def complete(self) -> bool:
        return self.certificate is not None and self.key is not None


@dataclass
class DeploymentInventory:
    """Everything P6 knows before planning; pure data, built without models or Docker."""

    package: str
    project: str
    design: DesignModel
    requirements: RequirementsDoc
    runtime: ProjectSpec
    code_plan: CodePlan
    facts: DeploymentFacts
    inputs: DeployInputs
    source_files: list[str] = field(default_factory=list)

    # --- design slices -------------------------------------------------------------

    def node(self, name: str) -> Node | None:
        return next((n for n in self.design.nodes if n.name == name), None)

    def component(self, name: str) -> Component | None:
        return next((c for c in self.design.components if c.name == name), None)

    def internal_components(self) -> list[Component]:
        return [c for c in self.design.components if c.kind != "external"]

    def application_nodes(self) -> list[Node]:
        """Container/host nodes that run the generated Python package."""
        nodes = []
        for node in self.design.nodes:
            if node.kind not in ("container", "host"):
                continue
            kinds = {c.kind for c in self._hosted(node)}
            if kinds & {"service", "library", "cli"}:
                nodes.append(node)
        return nodes

    def application_node(self) -> Node | None:
        nodes = self.application_nodes()
        return nodes[0] if len(nodes) == 1 else None

    def inbound_links(self, node: Node) -> list[tuple[Node, str]]:
        return [
            (other, link.protocol)
            for other in self.design.nodes
            for link in other.connects_to
            if link.node == node.name
        ]

    def outbound_links(self, node: Node) -> list[tuple[Node, str]]:
        result = []
        for link in node.connects_to:
            target = self.node(link.node)
            if target is not None:
                result.append((target, link.protocol))
        return result

    def decisions_for(self, refs: Sequence[str]) -> list[Decision]:
        wanted = set(refs)
        return [d for d in self.design.decisions if wanted & set(d.elements)]

    def deployment_requirements(self) -> list[str]:
        """Non-functional requirements and constraints (persistence, security, platform)."""
        return [r.id for r in self.requirements.requirements if r.type != "functional"]

    def tls(self) -> TlsEvidence:
        return TlsEvidence(
            certificate=_option(self.runtime.entrypoint, CERT_OPTIONS),
            key=_option(self.runtime.entrypoint, KEY_OPTIONS),
        )

    def protocol_of(self, node: Node) -> str | None:
        links = self.inbound_links(node)
        if not links:
            return None
        return "https" if any(TLS_WORDS.search(label) for _, label in links) else "http"

    def _hosted(self, node: Node) -> list[Component]:
        return [c for name in node.hosts if (c := self.component(name)) is not None]

    def hosted(self, node: Node) -> list[Component]:
        return self._hosted(node)

    def prompt_view(self) -> dict[str, object]:
        """The design slice, runtime contract and source facts a P6 agent may see."""
        refs = [f"node:{n.name}" for n in self.design.nodes] + [
            f"component:{c.name}" for c in self.design.components
        ]
        return {
            "nodes": [n.model_dump() for n in self.design.nodes],
            "components": [c.model_dump(exclude={"classes"}) for c in self.design.components],
            "decisions": [
                d.model_dump(include={"id", "title", "decision", "elements"})
                for d in self.decisions_for(refs)
            ],
            "requirements": [
                {
                    "id": r.id,
                    "type": r.type,
                    "title": r.title,
                    "description": r.description,
                    "acceptance": r.acceptance,
                }
                for r in self.requirements.requirements
            ],
            "runtime": self.runtime.model_dump(),
            "console_script": (
                {"name": self.code_plan.script_name, "callable": self.code_plan.script_callable}
                if self.code_plan.script_name
                else None
            ),
            "source_facts": {
                "env_reads": [
                    {"name": r.name, "default": r.default, "required": r.required, "at": r.path}
                    for r in self.facts.env_reads
                ],
                "get_routes": [r.path for r in self.facts.get_routes],
                "absolute_paths": self.facts.path_literals,
            },
        }


def build_inventory(
    requirements: RequirementsDoc,
    design: DesignModel,
    runtime: ProjectSpec,
    code_plan: CodePlan,
    facts: DeploymentFacts,
    inputs: DeployInputs,
    source_files: Sequence[str] = (),
) -> DeploymentInventory:
    return DeploymentInventory(
        package=code_plan.package,
        project=code_plan.project_name,
        design=design,
        requirements=requirements,
        runtime=runtime,
        code_plan=code_plan,
        facts=facts,
        inputs=inputs,
        source_files=sorted(source_files),
    )


# --- pre-render checks (each error becomes a question) --------------------------------


def prerender_findings(inventory: DeploymentInventory) -> list[DeployFinding]:
    design = inventory.design
    findings: list[DeployFinding] = []
    hosting: dict[str, list[str]] = {}
    for node in design.nodes:
        for name in node.hosts:
            hosting.setdefault(name, []).append(node.name)

    if not design.nodes or not any(
        c.kind != "external" for node in design.nodes for c in inventory.hosted(node)
    ):
        findings.append(
            _error(
                "missing-deployment-view",
                "The design has no deployment view: no node hosts an internal component. "
                "Add a deployment diagram in the Design tab (which machine or container runs "
                "the application?) before P6 can derive deployment artefacts.",
            )
        )
        return findings

    for component in inventory.internal_components():
        nodes = hosting.get(component.name, [])
        if len(nodes) != 1:
            where = "no node" if not nodes else f"{len(nodes)} nodes ({', '.join(nodes)})"
            findings.append(
                _error(
                    "unhosted-component",
                    f"Component {component.name} is hosted by {where}. Every internal "
                    "component must run on exactly one node of the deployment diagram; "
                    "assign it in the Design tab.",
                    subject=f"component:{component.name}",
                )
            )

    for node in design.nodes:
        hosted = inventory.hosted(node)
        if node.kind == "device":
            findings.append(
                _error(
                    "unsupported-node",
                    f"Node {node.name} is a device; P6 deploys to containers or a host only. "
                    "Model it as a container or host node, or as an external system.",
                    subject=f"node:{node.name}",
                )
            )
        elif node.kind == "container" and hosted and {c.kind for c in hosted} == {"ui"}:
            findings.append(
                _error(
                    "unsupported-node",
                    f"Container {node.name} hosts only UI components. A browser UI is served "
                    "by the application node; move it there or to the browser node.",
                    subject=f"node:{node.name}",
                )
            )
        elif node.kind == "container" and hosted and {c.kind for c in hosted} == {"database"}:
            technology = " ".join([*(c.technology for c in hosted), node.technology]).lower()
            if not any(name in technology for name in CATALOG):
                findings.append(
                    _error(
                        "unknown-service-technology",
                        f"Database container {node.name} uses a technology P6 cannot run "
                        f"({node.technology or 'unspecified'}). Supported: PostgreSQL or Redis "
                        "as a separate container, or an embedded SQLite file in the "
                        "application node.",
                        subject=f"node:{node.name}",
                    )
                )

    applications = inventory.application_nodes()
    if len(applications) > 1:
        findings.append(
            _error(
                "unsupported-topology",
                "More than one node would run the generated Python package ("
                + ", ".join(n.name for n in applications)
                + "). P4 generates one application with one entrypoint; keep one application "
                "node and model the others as separate services or external systems.",
            )
        )
        return findings
    if not applications:
        findings.append(
            _error(
                "missing-deployment-view",
                "No container or host node runs the application's components.",
            )
        )
        return findings

    app = applications[0]
    runtime = inventory.runtime
    inbound = inventory.inbound_links(app)
    if inbound and runtime.port is None:
        findings.append(
            _error(
                "port-missing",
                f"{', '.join(n.name for n, _ in inbound)} connects to {app.name}, but the "
                "runtime contract declares no port. Revise the code phase so the application "
                "listens on a declared port.",
                subject=f"node:{app.name}",
            )
        )
    if runtime.port is not None and not inbound and app.kind == "container":
        findings.append(
            _error(
                "port-missing",
                f"The runtime contract declares port {runtime.port}, but no node connects to "
                f"{app.name} in the deployment diagram. Add the client link (e.g. Browser → "
                f"{app.name} over HTTP) or remove the port.",
                subject=f"node:{app.name}",
            )
        )

    if inventory.protocol_of(app) == "https" and not inventory.tls().complete:
        findings.append(
            DeployFinding(
                rule="tls-not-provided",
                severity="error",
                message=(
                    f"The deployment diagram says clients reach {app.name} over HTTPS/TLS, but "
                    "the entrypoint has no certificate/key option (--certfile/--keyfile or "
                    "--ssl-certfile/--ssl-keyfile). Options: (a) revise the code phase to "
                    "terminate TLS, (b) change the link to HTTP in the Design tab, or "
                    "(c) accept this deviation explicitly: the deployment then serves plain "
                    "HTTP and the README says so."
                ),
                subject=f"node:{app.name}",
                waivable=True,
            )
        )

    for name in runtime.required_env:
        if not inventory.facts.reads(name):
            findings.append(
                _error(
                    "required-env-unread",
                    f"The runtime contract requires {name}, but the source never reads it "
                    "(os.environ / os.getenv). Revise the code phase or drop the variable.",
                )
            )

    if not _entrypoint_resolvable(inventory):
        findings.append(
            _error(
                "entrypoint-unresolvable",
                f"The entrypoint {' '.join(runtime.entrypoint)!r} is neither a declared "
                "console script, a module of the package (python -m), nor an executable of a "
                "declared dependency. Revise the code phase's runtime contract.",
            )
        )
    return findings


def _entrypoint_resolvable(inventory: DeploymentInventory) -> bool:
    entrypoint = inventory.runtime.entrypoint
    first = entrypoint[0]
    if first in {name for name, _ in inventory.runtime.scripts}:
        return True
    if first in ("python", "python3") and len(entrypoint) >= 3 and entrypoint[1] == "-m":
        module = entrypoint[2].replace(".", "/")
        candidates = {f"src/{module}.py", f"src/{module}/__main__.py"}
        return bool(candidates & set(inventory.source_files))
    distribution = DEPENDENCY_EXECUTABLES.get(first)
    if distribution is None:
        return False
    declared = {
        re.split(r"[<>=!~\[; ]", d, maxsplit=1)[0].lower() for d in inventory.runtime.dependencies
    }
    return distribution in declared


# --- the mechanical part of a plan ------------------------------------------------------


def baseline_plan(inventory: DeploymentInventory) -> DeploymentPlan:
    """The deterministic plan for an inventory without pre-render errors.

    Includes one minimal probe; the planner adds requirement-based probes, reasons and notes.
    Raises ValueError when the inventory cannot be deployed (pre-render errors).
    """
    errors = [f for f in prerender_findings(inventory) if f.severity == "error" and not f.waivable]
    if errors:
        raise ValueError("inventory has pre-render errors: " + ", ".join(f.rule for f in errors))
    app = inventory.application_node()
    assert app is not None
    hosted = inventory.hosted(app)
    targets: list[Target] = []
    roles: list[NodeRole] = []
    app_ref = f"node:{app.name}"
    sources = [ArtifactSource(ref=app_ref)]

    for node in inventory.design.nodes:
        if node.name == app.name:
            continue
        if node.kind == "browser":
            roles.append(
                NodeRole(
                    node=f"node:{node.name}",
                    role="client",
                    reason="Runs in the user's browser; served by the application, no artefact.",
                )
            )
        elif node.kind == "external":
            roles.append(
                NodeRole(
                    node=f"node:{node.name}",
                    role="external",
                    reason="Provider-managed system outside this deployment; reached over the "
                    "network and configured through environment variables.",
                )
            )
        elif node.kind == "container":
            targets.append(_catalog_target(inventory, node))

    catalog_services = [t.service for t in targets if isinstance(t, ComposeTarget)]
    volumes, data_env = _data_volumes(inventory, app, hosted)
    env = _env_bindings(inventory, app) + data_env
    components = [f"component:{c.name}" for c in hosted]

    if app.kind == "host":
        application: Target = HostTarget(
            node=app_ref, components=components, env=env, data_dirs=volumes
        )
        probe: HttpProbe | CliProbe = CliProbe(
            id="PRB-1", args=["--help"], expect_exit=0, sources=sources
        )
    else:
        protocol = inventory.protocol_of(app)
        tls = inventory.tls()
        https = protocol == "https" and tls.complete
        secrets = (
            [
                SecretFile(
                    name="tls-cert", target=tls.certificate, kind="tls_certificate", sources=sources
                ),
                SecretFile(name="tls-key", target=tls.key, kind="tls_key", sources=sources),
            ]
            if https and tls.certificate is not None and tls.key is not None
            else []
        )
        service = _slug(app.name)
        application = ComposeTarget(
            node=app_ref,
            service=service,
            role="application",
            components=components,
            port=inventory.runtime.port,
            published=inventory.runtime.port is not None,
            protocol=("https" if https else "http") if inventory.runtime.port else None,
            env=env,
            volumes=volumes,
            secrets=secrets,
            depends_on=catalog_services,
        )
        routes = [r.path for r in inventory.facts.get_routes]
        path = "/" if "/" in routes or not routes else routes[0]
        probe = HttpProbe(
            id="PRB-1",
            service=service,
            path=path,
            expect_status=SUCCESS_STATUSES,
            sources=sources,
        )
    return DeploymentPlan(
        package=inventory.package,
        inputs=inventory.inputs,
        targets=[application, *targets],
        node_roles=roles,
        probes=[probe],
    )


def _catalog_target(inventory: DeploymentInventory, node: Node) -> ComposeTarget:
    hosted = inventory.hosted(node)
    technology = " ".join([*(c.technology for c in hosted), node.technology]).lower()
    image = next(image for name, image in CATALOG.items() if name in technology)
    assert image in CATALOG_IMAGES
    service = _slug(node.name)
    return ComposeTarget(
        node=f"node:{node.name}",
        service=service,
        role="catalog",
        catalog_image=image,
        components=[f"component:{c.name}" for c in hosted],
        volumes=[
            DataVolume(
                name=f"{service}-data",
                mount_path="/var/lib/postgresql/data" if "postgres" in image else "/data",
                component=f"component:{hosted[0].name}",
            )
        ],
    )


def _env_bindings(inventory: DeploymentInventory, app: Node) -> list[EnvBinding]:
    return [
        EnvBinding(
            name=name,
            kind=classify_env(name),
            required=True,
            origin="runtime_required",
            reason="Required by the runtime contract (pyproject.toml [tool.aise]).",
            sources=[ArtifactSource(ref=f"node:{app.name}")],
        )
        for name in inventory.runtime.required_env
    ]


def classify_env(name: str) -> Literal["secret", "url", "config"]:
    if any(word in name for word in SECRET_WORDS):
        return "secret"
    if name.endswith(URL_SUFFIXES):
        return "url"
    return "config"


DATA_FILE = re.compile(r"\.(db|sqlite|sqlite3|json)$")
DATA_ENV = re.compile(r"(DATABASE|DB_PATH|DB_FILE|DATA_DIR|DATA_PATH|STORAGE_PATH)")


def _data_volumes(
    inventory: DeploymentInventory, app: Node, hosted: list[Component]
) -> tuple[list[DataVolume], list[EnvBinding]]:
    """One named volume per embedded (file-based) database the application node hosts.

    The mount path is where the code demonstrably writes: an absolute path literal, or else a
    path-configuring environment variable the code reads, which the plan then points at the
    volume (a code-observed config binding).
    """
    # a file database embedded in a service or library needs the volume too (tic-tac-toe
    # walkthrough: sqlite3 inside GameService got none, and every page answered 500)
    candidates = [
        c
        for c in hosted
        if c.kind in ("database", "service", "library")
        and any(t in c.technology.lower() for t in FILE_DATABASES)
    ]
    explicit = [c for c in candidates if c.kind == "database"]
    databases = explicit or candidates[:1]  # one embedded file, one volume
    volumes: list[DataVolume] = []
    env: list[EnvBinding] = []
    for database in databases:
        name = f"{_slug(database.name)}-data"
        component = f"component:{database.name}"
        literal = _absolute_data_literal(inventory)
        if literal is not None:
            mount, expect = literal
            volumes.append(
                DataVolume(name=name, mount_path=mount, component=component, expect_file=expect)
            )
            continue
        read = next(
            (
                r
                for r in inventory.facts.env_reads
                if DATA_ENV.search(r.name) and r.name not in inventory.runtime.required_env
            ),
            None,
        )
        expect = None
        value = DEFAULT_DATA_PATH
        if read is not None and read.default and DATA_FILE.search(read.default):
            expect = PurePosixPath(read.default).name
            value = f"{DEFAULT_DATA_PATH}/{expect}"
        volumes.append(
            DataVolume(
                name=name,
                mount_path=DEFAULT_DATA_PATH,
                component=component,
                via_env=[read.name] if read is not None else [],
                expect_file=expect,
            )
        )
        if read is not None:
            env.append(
                EnvBinding(
                    name=read.name,
                    kind="config",
                    required=False,
                    value=value,
                    origin="code_observed",
                    reason=f"Points the {database.name} file at the {name} volume "
                    f"(read in {read.path}:{read.line}).",
                    sources=[ArtifactSource(ref=component)],
                )
            )
    return volumes, env


def _absolute_data_literal(inventory: DeploymentInventory) -> tuple[str, str | None] | None:
    """An absolute data-file literal such as `/data/library.db` → (`/data`, `library.db`).

    Only file-like literals count: route strings such as `/books/register` are not data paths.
    """
    for literal in inventory.facts.path_literals:
        parts = PurePosixPath(literal).parts
        if (
            len(parts) >= 3
            and DATA_FILE.search(parts[-1])
            and parts[1] not in ("run", "tmp", "etc", "usr", "proc", "dev", "sys")
        ):
            return f"/{parts[1]}", "/".join(parts[2:])
    return None


def _option(arguments: Sequence[str], names: Sequence[str]) -> str | None:
    for index, argument in enumerate(arguments):
        for name in names:
            if argument == name and index + 1 < len(arguments):
                return arguments[index + 1]
            if argument.startswith(name + "="):
                return argument.split("=", 1)[1]
    return None


def _slug(name: str) -> str:
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name)
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (text or "app")[:63] if text[:1].isalpha() else f"s-{text}"[:63]


def _error(rule: str, message: str, subject: str | None = None) -> DeployFinding:
    return DeployFinding(rule=rule, severity="error", message=message, subject=subject)


def known_refs(inventory: DeploymentInventory) -> set[str]:
    design = inventory.design
    refs = {f"node:{n.name}" for n in design.nodes}
    refs |= {f"component:{c.name}" for c in design.components}
    refs |= {d.id for d in design.decisions}
    refs |= {u.id for u in design.use_cases}
    refs |= {r.id for r in inventory.requirements.requirements}
    return refs


def slug(name: str) -> str:
    return _slug(name)
