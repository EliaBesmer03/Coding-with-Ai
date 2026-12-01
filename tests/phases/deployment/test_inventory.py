"""Inventory, pre-render questions and the deterministic baseline plan."""

import pytest

from aise.phases.deployment.inventory import baseline_plan, prerender_findings
from aise.phases.deployment.models import ComposeTarget, HostTarget
from aise.phases.design.model import Component, Link, Node
from tests.phases.deployment.conftest import inventory_of


def rules(case: str, **changes: object) -> list[str]:
    inventory = inventory_of(case)
    for key, value in changes.items():
        if key == "runtime":
            inventory.runtime = value  # type: ignore[assignment]
        else:
            setattr(inventory.design, key, value)
    return [f.rule for f in prerender_findings(inventory)]


def test_showcases_pass_or_ask_exactly_the_tls_question() -> None:
    assert rules("todo-cli") == []
    assert rules("library-web") == []
    findings = prerender_findings(inventory_of("group-chat"))
    assert [(f.rule, f.waivable) for f in findings] == [("tls-not-provided", True)]
    assert "accept this deviation" in findings[0].message


def test_missing_deployment_view() -> None:
    assert rules("todo-cli", nodes=[]) == ["missing-deployment-view"]


def test_unhosted_and_doubly_hosted_components() -> None:
    inventory = inventory_of("library-web")
    nodes = [n.model_copy(deep=True) for n in inventory.design.nodes]
    nodes[1].hosts.remove("Domain")
    assert "unhosted-component" in rules("library-web", nodes=nodes)
    nodes = [n.model_copy(deep=True) for n in inventory.design.nodes]
    nodes.append(Node(name="Extra", kind="container", hosts=["Domain"]))
    assert "unsupported-topology" in rules("library-web", nodes=nodes)


def test_device_and_ui_only_container_are_unsupported() -> None:
    inventory = inventory_of("library-web")
    nodes = [*inventory.design.nodes, Node(name="Kiosk", kind="device")]
    assert "unsupported-node" in rules("library-web", nodes=nodes)
    components = [*inventory.design.components, Component(name="Panel", kind="ui")]
    nodes = [*inventory.design.nodes, Node(name="Ui", kind="container", hosts=["Panel"])]
    found = rules("library-web", nodes=nodes, components=components)
    assert "unsupported-node" in found


def test_unknown_database_container_technology() -> None:
    inventory = inventory_of("library-web")
    components = [
        *inventory.design.components,
        Component(name="Db2", kind="database", technology="Oracle"),
    ]
    nodes = [*inventory.design.nodes, Node(name="DbBox", kind="container", hosts=["Db2"])]
    assert "unknown-service-technology" in rules("library-web", nodes=nodes, components=components)


def test_port_missing_both_ways() -> None:
    inventory = inventory_of("library-web")
    runtime = inventory.runtime.model_copy(update={"port": None})
    assert "port-missing" in rules("library-web", runtime=runtime)
    nodes = [n.model_copy(update={"connects_to": []}) for n in inventory.design.nodes]
    assert "port-missing" in rules("library-web", nodes=nodes)


def test_required_env_must_be_read_by_code() -> None:
    runtime = inventory_of("library-web").runtime
    runtime = runtime.model_copy(update={"required_env": ["SECRET_KEY", "NEVER_READ"]})
    assert rules("library-web", runtime=runtime) == ["required-env-unread"]


@pytest.mark.parametrize(
    ("entrypoint", "ok"),
    [
        (["todo"], True),
        (["python", "-m", "todo_cli.cli"], True),
        (["python", "-m", "missing.module"], False),
        (["gunicorn", "app:app"], False),  # not a declared dependency of todo-cli
        (["bash", "-c", "x"], False),
    ],
)
def test_entrypoint_resolution(entrypoint: list[str], ok: bool) -> None:
    runtime = inventory_of("todo-cli").runtime.model_copy(update={"entrypoint": entrypoint})
    assert ("entrypoint-unresolvable" not in rules("todo-cli", runtime=runtime)) is ok


def test_baseline_plans_follow_the_diagrams() -> None:
    todo = baseline_plan(inventory_of("todo-cli"))
    assert isinstance(todo.application(), HostTarget) and todo.node_roles == []

    library = baseline_plan(inventory_of("library-web"))
    app = library.application()
    assert isinstance(app, ComposeTarget)
    assert (app.port, app.protocol, app.published) == (8000, "https", True)
    assert [(v.mount_path, v.expect_file) for v in app.volumes] == [("/data", "library.db")]
    assert [s.target for s in app.secrets] == ["/run/secrets/tls.crt", "/run/secrets/tls.key"]
    assert [(b.name, b.kind) for b in app.env] == [("SECRET_KEY", "secret")]

    chat = baseline_plan(inventory_of("group-chat"))
    app = chat.application()
    assert isinstance(app, ComposeTarget) and app.protocol == "http" and app.secrets == []
    kinds = {b.name: (b.kind, b.value) for b in app.env}
    assert kinds == {
        "SESSION_SECRET": ("secret", None),
        "TRANSLATION_API_KEY": ("secret", None),
        "TRANSLATION_API_URL": ("url", None),
        "GROUP_CHAT_DATABASE": ("config", "/data/group_chat.sqlite3"),
    }
    assert [(r.node, r.role) for r in chat.node_roles] == [
        ("node:Browser", "client"),
        ("node:TranslationApiEndpoint", "external"),
    ]


def test_baseline_plan_refuses_undeployable_inventory() -> None:
    inventory = inventory_of("todo-cli")
    inventory.design.nodes = []
    with pytest.raises(ValueError, match="missing-deployment-view"):
        baseline_plan(inventory)


def test_route_strings_are_not_data_paths() -> None:
    chat = baseline_plan(inventory_of("group-chat")).application()
    assert isinstance(chat, ComposeTarget)
    assert chat.volumes[0].mount_path == "/data"  # not /api from "/api/groups"


def test_catalog_database_container_becomes_a_catalog_service() -> None:
    inventory = inventory_of("library-web")
    inventory.design.components = [
        *inventory.design.components,
        Component(name="Cache", kind="database", technology="Redis 7"),
    ]
    nodes = [n.model_copy(deep=True) for n in inventory.design.nodes]
    nodes[1].connects_to.append(Link(node="CacheBox", protocol="TCP"))
    nodes.append(Node(name="CacheBox", kind="container", hosts=["Cache"]))
    inventory.design.nodes = nodes
    plan = baseline_plan(inventory)
    catalog = [t for t in plan.targets if isinstance(t, ComposeTarget) and t.role == "catalog"]
    assert catalog[0].catalog_image == "redis:7-alpine"
    assert plan.application().depends_on == ["cache-box"]  # type: ignore[union-attr]


def test_prompt_view_has_design_runtime_and_facts_but_no_source() -> None:
    view = inventory_of("group-chat").prompt_view()
    assert {"nodes", "components", "decisions", "requirements", "runtime", "source_facts"} <= set(
        view
    )
    text = str(view)
    assert "def " not in text and "import " not in text


def test_sqlite_embedded_in_a_service_component_still_gets_a_volume() -> None:
    """Found in the tic-tac-toe walkthrough: the design put sqlite3 into the GameService
    component instead of a database component; the plan got no volume, the read-only container
    could not create /data/tictactoe.db and every page answered 500."""
    inventory = inventory_of("library-web")
    components = [c.model_copy(deep=True) for c in inventory.design.components]
    database = next(c for c in components if c.kind == "database")
    database.kind = "service"
    database.technology = "Python 3.12, sqlite3"
    inventory.design.components = components

    app = baseline_plan(inventory).application()

    assert isinstance(app, ComposeTarget)
    assert [(v.mount_path, v.expect_file) for v in app.volumes] == [("/data", "library.db")]
