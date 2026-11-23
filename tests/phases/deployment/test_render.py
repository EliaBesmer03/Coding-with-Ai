"""Deterministic rendering: golden files per showcase shape and safe serialisation."""

import json
import os
import shlex
import subprocess

import pytest
import yaml

from aise.adapters.python import PythonAdapter
from aise.phases.deployment.checks import parse_compose
from aise.phases.deployment.models import ArtifactSource, CliProbe, EnvBinding
from aise.phases.deployment.render import (
    COMPOSE,
    CONFIG_EXAMPLE,
    DOCKERFILE,
    ENV_EXAMPLE,
    INSTALL,
    README,
    RUN,
    RUN_BLOCK_START,
    dump_yaml,
    render_artifacts,
    render_plan,
)
from tests.phases.deployment.conftest import GOLDEN, inventory_of, plan_of, rendered

UPDATE = os.environ.get("AISE_UPDATE_GOLDEN") == "1"
SRC = [ArtifactSource(ref="node:TodoRuntime")]


def test_rendering_matches_golden_files(case: str) -> None:
    files = rendered(case)
    root = GOLDEN / case
    if UPDATE:
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
    expected = {
        path.relative_to(root).as_posix(): path.read_text()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert files == expected


def test_rendering_is_deterministic(case: str) -> None:
    assert rendered(case) == rendered(case)


def test_targets_produce_only_their_files() -> None:
    assert set(rendered("todo-cli")) == {INSTALL, RUN, CONFIG_EXAMPLE, README}
    assert set(rendered("library-web")) == {
        DOCKERFILE,
        "deploy/Dockerfile.dockerignore",
        COMPOSE,
        ENV_EXAMPLE,
        README,
    }


def test_every_file_starts_with_trace_tags(case: str) -> None:
    for path, text in rendered(case).items():
        head = "\n".join(text.splitlines()[:2])
        assert "@trace -> node:" in head, path


def test_compose_scalars_are_quoted_and_parse_back() -> None:
    text = rendered("library-web")[COMPOSE]
    document = parse_compose(text)
    service = document["services"]["application-container"]
    assert service["ports"] == ["127.0.0.1:8000:8000"]
    assert service["read_only"] is True and service["cap_drop"] == ["ALL"]
    assert service["environment"]["SECRET_KEY"].startswith("${SECRET_KEY:?")
    assert '"user": "1000:1000"' in text


def test_yaml_dump_never_emits_unquoted_strings() -> None:
    text = dump_yaml({"a": "yes", "b": "on", "c": "1.0", "d": "*anchor", "e": "x: y"})
    assert yaml.safe_load(text) == {"a": "yes", "b": "on", "c": "1.0", "d": "*anchor", "e": "x: y"}


def test_env_examples_hold_names_not_secret_values() -> None:
    text = rendered("group-chat")[ENV_EXAMPLE]
    assert "SESSION_SECRET=\n" in text and "TRANSLATION_API_URL=\n" in text
    assert "GROUP_CHAT_DATABASE=/data/group_chat.sqlite3\n" in text


def test_readme_documents_run_commands_tls_and_deviation() -> None:
    library = rendered("library-web")[README]
    assert RUN_BLOCK_START in library and "openssl req -x509" in library
    assert "docker compose -f deploy/docker-compose.yml up --build" in library
    chat = rendered("group-chat")[README]
    assert "## Accepted deviations" in chat and "tls-not-provided" in chat
    assert "node:TranslationApiEndpoint" in chat


def test_shell_scripts_are_valid_posix_sh() -> None:
    files = rendered("todo-cli")
    for path in (INSTALL, RUN):
        result = subprocess.run(["sh", "-n"], input=files[path], text=True, capture_output=True)
        assert result.returncode == 0, result.stderr


def test_run_script_quotes_plan_values_and_reads_config_as_data() -> None:
    inventory = inventory_of("todo-cli")
    plan = plan_of("todo-cli", inventory)
    target = plan.targets[0]
    hostile = EnvBinding(
        name="TODO_MODE",
        kind="config",
        required=False,
        value="a",
        origin="code_observed",
        reason="x",
        sources=SRC,
    )
    plan = plan.model_copy(
        update={
            "targets": [target.model_copy(update={"env": [hostile]})],
            "probes": [CliProbe(id="PRB-1", args=["add", "$(rm -rf /)"], sources=SRC)],
        }
    )
    files = render_artifacts(plan, inventory.runtime, inventory.code_plan, PythonAdapter())
    run = files[RUN]
    assert "TODO_MODE) export" in run
    commands = [line.strip() for line in run.splitlines() if not line.lstrip().startswith("#")]
    assert not any(line.startswith(("source ", ". ")) for line in commands)
    assert "rm -rf" not in run  # probes are never rendered into scripts
    assert run.rstrip().endswith('"$@"')


def test_host_command_quotes_entrypoint_arguments() -> None:
    inventory = inventory_of("todo-cli")
    runtime = inventory.runtime.model_copy(update={"entrypoint": ["todo", "a b", "$(x)"]})
    files = render_artifacts(plan_of("todo-cli"), runtime, inventory.code_plan, PythonAdapter())
    last = files[RUN].rstrip().splitlines()[-1]
    assert shlex.split(last.removeprefix("exec "))[-3:] == ["a b", "$(x)", "$@"]


def test_render_plan_is_canonical(case: str) -> None:
    text = render_plan(plan_of(case))
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


@pytest.mark.parametrize("case_name", ["library-web", "group-chat"])
def test_dockerfile_uses_exec_form_and_non_root(case_name: str) -> None:
    lines = rendered(case_name)[DOCKERFILE].splitlines()
    assert "USER app" in lines
    for line in lines:
        if line.startswith(("RUN", "CMD", "HEALTHCHECK CMD")):
            payload = (
                line.split(" ", 2)[-1] if line.startswith("HEALTHCHECK") else line.split(" ", 1)[1]
            )
            assert isinstance(json.loads(payload), list), line
