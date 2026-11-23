import json
import tomllib
from pathlib import Path

import pytest

from aise.adapters import ProjectSpec
from aise.phases.codegen import (
    CodeFinding,
    CodePlan,
    Dependency,
    load_plan,
    load_runtime,
    render_pyproject,
    render_readme,
)
from aise.store import Author, FileChange, Workspace

from .conftest import todo_plan

AGENT = Author(kind="agent", name="code-agent")


def workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")


def save_pyproject(target: Workspace, text: str) -> None:
    target.save([FileChange(path="pyproject.toml", content=text)], AGENT, "code metadata")


def configured_plan() -> CodePlan:
    plan = todo_plan()
    plan.dependencies = [
        Dependency(
            requirement="uvicorn>=0.30",
            reason="ASGI server",
            design_refs=["component:TodoCli"],
        ),
        Dependency(
            requirement="fastapi>=0.110",
            reason="HTTP boundary",
            design_refs=["D-1"],
        ),
    ]
    plan.runtime.required_env = ["STORAGE_PATH", "API_URL"]
    plan.runtime.port = 8000
    return plan


def test_pyproject_rendering_is_deterministic_and_stably_sorted() -> None:
    plan = configured_plan()

    first = render_pyproject(plan)
    second = render_pyproject(plan)
    parsed = tomllib.loads(first)

    assert first == second
    assert first.endswith("\n")
    assert parsed["project"]["dependencies"] == ["fastapi>=0.110", "uvicorn>=0.30"]
    assert parsed["tool"]["aise"]["required_env"] == ["API_URL", "STORAGE_PATH"]
    assert parsed["tool"]["aise"]["entrypoint"] == ["python", "-m", "todo.cli"]


def test_optional_script_and_port_sections_only_appear_when_configured() -> None:
    plan = todo_plan()
    with_script = render_pyproject(plan)
    plan.script_name = None
    plan.script_callable = None
    without_optional_sections = render_pyproject(plan)
    plan.runtime.port = 8000
    with_port = render_pyproject(plan)

    assert "[project.scripts]" in with_script
    assert "port =" not in with_script
    assert "[project.scripts]" not in without_optional_sections
    assert "port =" not in without_optional_sections
    assert "port = 8000" in with_port


def test_readme_lists_runtime_components_dependencies_and_sorted_findings() -> None:
    plan = configured_plan()
    findings = [
        CodeFinding(
            rule="design-ambiguity",
            severity="warning",
            message="Persistence retry policy is unspecified",
            design_ref="D-1",
        ),
        CodeFinding(
            rule="dynamic-call",
            severity="warning",
            message="Call target is best effort",
            path="src/todo/service.py",
        ),
    ]

    text = render_readme(plan, list(reversed(findings)))

    assert "`python -m todo.cli`" in text
    assert "Port: `8000`" in text
    assert "`API_URL`" in text and "`STORAGE_PATH`" in text
    assert "`fastapi>=0.110`" in text and "`uvicorn>=0.30`" in text
    assert "### Storage" in text and "`src/todo/domain.py`" in text
    assert "### TodoCli" in text and "`src/todo/cli.py`" in text
    assert text.index("design-ambiguity") < text.index("dynamic-call")
    assert text == render_readme(plan, list(reversed(findings)))


def test_rendered_runtime_round_trips_through_workspace(tmp_path: Path) -> None:
    plan = configured_plan()
    target = workspace(tmp_path)
    save_pyproject(target, render_pyproject(plan))

    runtime = load_runtime(target)

    assert runtime == ProjectSpec(
        entrypoint=["python", "-m", "todo.cli"],
        port=8000,
        dependencies=["fastapi>=0.110", "uvicorn>=0.30"],
        python="3.12",
        required_env=["API_URL", "STORAGE_PATH"],
        scripts=[("todo", "todo.cli:main")],  # [project.scripts], for P6 deployment
    )


def test_rendered_generation_plan_round_trips_through_workspace(tmp_path: Path) -> None:
    plan = configured_plan()
    target = workspace(tmp_path)
    save_pyproject(target, render_pyproject(plan))

    assert load_plan(target) == plan


def base_pyproject(tool_lines: list[str]) -> str:
    return "\n".join(
        [
            "[project]",
            'name = "todo"',
            'version = "0.1.0"',
            'requires-python = ">=3.12"',
            "dependencies = []",
            "",
            "[tool.aise]",
            *tool_lines,
            "",
        ]
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[project\n", "TOML"),
        (
            "\n".join(
                [
                    "[project]",
                    'name = "todo"',
                    'version = "0.1.0"',
                    'requires-python = ">=3.12"',
                    "dependencies = []",
                ]
            ),
            "tool.aise",
        ),
        (
            base_pyproject(
                ['entrypoint = ["python"]', "required_env = []", 'shell = "echo unsafe"']
            ),
            "unknown tool.aise",
        ),
        (base_pyproject(['entrypoint = "python"', "required_env = []"]), "entrypoint"),
        (base_pyproject(['entrypoint = ["python"]']), "required_env"),
        (
            base_pyproject(['entrypoint = ["python"]', 'required_env = ["API_KEY=value"]']),
            "environment|required_env",
        ),
        (
            base_pyproject(['entrypoint = ["python"]', "required_env = []"]).replace(
                "dependencies = []",
                'dependencies = ["pkg @ https://example.com/pkg.whl"]',
            ),
            "registry",
        ),
        (
            base_pyproject(['entrypoint = ["python"]', "required_env = []"]).replace(
                'requires-python = ">=3.12"', 'requires-python = "~=3.12"'
            ),
            "requires-python",
        ),
        (
            base_pyproject(['entrypoint = ["python"]', "required_env = []"]).replace(
                'name = "todo"', 'name = "../todo"'
            ),
            "project.name",
        ),
        (
            base_pyproject(['entrypoint = ["python"]', "required_env = []"]).replace(
                'version = "0.1.0"', 'version = "not a version"'
            ),
            "project.version",
        ),
        (
            base_pyproject(['entrypoint = ["python"]', "required_env = []"]).replace(
                "dependencies = []", 'dependencies = ["Demo>=1", "demo<3"]'
            ),
            "duplicate",
        ),
    ],
)
def test_runtime_loader_rejects_malformed_or_undocumented_contracts(
    tmp_path: Path, text: str, message: str
) -> None:
    target = workspace(tmp_path)
    save_pyproject(target, text)

    with pytest.raises(ValueError, match=message):
        load_runtime(target)


def test_runtime_loader_does_not_import_project_code(tmp_path: Path) -> None:
    target = workspace(tmp_path)
    marker = target.root / "executed.txt"
    target.save(
        [
            FileChange(
                path="src/todo/__init__.py",
                content=f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n",
            ),
            FileChange(
                path="pyproject.toml",
                content=base_pyproject(
                    ['entrypoint = ["python", "-m", "todo"]', "required_env = []"]
                ),
            ),
        ],
        AGENT,
        "generated code",
    )

    runtime = load_runtime(target)

    assert runtime.entrypoint == ["python", "-m", "todo"]
    assert not marker.exists()


@pytest.mark.parametrize(
    ("codegen_lines", "message"),
    [
        ([], "tool.aise.codegen"),
        (["plan = 42"], "JSON string"),
        (['plan = "{}"'], "invalid tool.aise.codegen plan"),
        (
            [
                f"plan = {json.dumps(todo_plan().model_dump_json())}",
                "unexpected = true",
            ],
            "unknown tool.aise.codegen",
        ),
    ],
)
def test_plan_loader_rejects_missing_or_malformed_metadata(
    tmp_path: Path, codegen_lines: list[str], message: str
) -> None:
    target = workspace(tmp_path)
    text = base_pyproject(['entrypoint = ["python"]', "required_env = []"])
    if codegen_lines:
        text += "\n[tool.aise.codegen]\n" + "\n".join(codegen_lines) + "\n"
    save_pyproject(target, text)

    with pytest.raises(ValueError, match=message):
        load_plan(target)
