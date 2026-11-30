from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from aise.phases.codegen import (
    AddFile,
    CodeFinding,
    CodePlan,
    DeleteFile,
    Dependency,
    FileEdit,
    GeneratedFile,
    GenerationUnit,
    PlannedFile,
    ReplaceFile,
    RuntimeSpec,
)


def plan_data() -> dict[str, Any]:
    return {
        "package": "Todo-App",
        "project_name": "Todo-App",
        "dependencies": [
            {
                "requirement": "fastapi>=0.100",
                "reason": "HTTP boundary selected in component:Api",
                "design_refs": ["component:Api", "D-2"],
            }
        ],
        "runtime": {
            "entrypoint": ["python", "-m", "todo_app.cli"],
            "required_env": ["DATABASE_URL"],
        },
        "script_name": "Todo_CLI",
        "script_callable": "todo_app.cli:main",
        "units": [
            {
                "component": "Domain",
                "files": [
                    {
                        "path": "src/todo_app/domain.py",
                        "component": "Domain",
                        "purpose": "Task domain model",
                        "kind": "python",
                        "design_elements": ["class:Task"],
                        "requirements": ["REQ-1"],
                        "use_cases": ["UC-1"],
                    }
                ],
            }
        ],
    }


def test_code_plan_round_trips_and_normalises_public_names() -> None:
    plan = CodePlan.model_validate(plan_data())

    assert plan.package == "todo_app"
    assert plan.project_name == "todo-app"
    assert plan.version == "0.1.0"
    assert plan.script_name == "todo-cli"
    assert CodePlan.model_validate_json(plan.model_dump_json()) == plan


def test_model_defaults_do_not_leak_between_instances() -> None:
    first = RuntimeSpec(entrypoint=["python", "-m", "todo.cli"])
    second = RuntimeSpec(entrypoint=["python", "-m", "todo.cli"])

    first.required_env.append("TOKEN_NAME")

    assert second.required_env == []


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("package", "../todo", "package"),
        ("package", "class", "package"),
        ("project_name", "https://example.com/pkg", "project"),
        ("version", "tomorrow", "version"),
        ("script_name", "bad command", "script"),
        ("script_callable", "todo.cli", "callable"),
    ],
)
def test_code_plan_rejects_invalid_public_names(field: str, value: str, message: str) -> None:
    data = plan_data()
    data[field] = value

    with pytest.raises(ValidationError, match=message):
        CodePlan.model_validate(data)


def test_script_name_and_callable_must_be_configured_together() -> None:
    data = plan_data()
    data["script_callable"] = None

    with pytest.raises(ValidationError, match="together"):
        CodePlan.model_validate(data)


@pytest.mark.parametrize(
    "runtime",
    [
        {"entrypoint": []},
        {"entrypoint": ["python", ""]},
        {"entrypoint": ["python\n-m"]},
        {"entrypoint": ["python"], "required_env": ["api-key"]},
        {"entrypoint": ["python"], "required_env": ["API_KEY", "API_KEY"]},
        {"entrypoint": ["python"], "port": 0},
        {"entrypoint": ["python"], "port": 65536},
    ],
)
def test_runtime_rejects_unsafe_or_ambiguous_values(runtime: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RuntimeSpec.model_validate(runtime)


def test_dependency_accepts_registry_pep508_requirement() -> None:
    dependency = Dependency(
        requirement='httpx[http2]>=0.28; python_version >= "3.12"',
        reason="HTTP client required by component:Gateway",
    )

    assert dependency.requirement.startswith("httpx[http2]>=0.28")


@pytest.mark.parametrize("requirement", ["req-3", "NFR-1", "con-9", "UC-2", "D-4"])
def test_dependency_rejects_requirement_and_trace_ids_as_package_names(
    requirement: str,
) -> None:
    with pytest.raises(ValidationError, match=r"package name"):
        Dependency(requirement=requirement, reason="wrong field")


@pytest.mark.parametrize(
    "requirement",
    [
        "library @ https://example.com/library.whl",
        "library @ git+https://example.com/repository.git",
        "../library",
        "/tmp/library",
        "-e library",
        "--index-url https://example.com/simple",
    ],
)
def test_dependency_rejects_non_registry_sources(requirement: str) -> None:
    with pytest.raises(ValidationError, match=r"registry|PEP 508"):
        Dependency(requirement=requirement, reason="not allowed")


def test_code_plan_rejects_duplicate_dependencies_after_name_normalisation() -> None:
    data = plan_data()
    data["dependencies"] = [
        {"requirement": "FastAPI>=0.100", "reason": "first"},
        {"requirement": "fastapi<1", "reason": "second"},
    ]

    with pytest.raises(ValidationError, match=r"duplicate dependency.*fastapi"):
        CodePlan.model_validate(data)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/src/todo/app.py",
        "../src/todo/app.py",
        "src/../todo/app.py",
        "src//todo.py",
        "src\\todo.py",
        ".git/hooks/pre-commit",
        "src/todo\x00.py",
    ],
)
def test_file_models_reject_non_plain_relative_posix_paths(path: str) -> None:
    with pytest.raises(ValidationError, match="path"):
        PlannedFile(
            path=path,
            component="Domain",
            purpose="Task domain model",
            kind="python",
        )


def test_generation_unit_requires_at_least_one_file() -> None:
    with pytest.raises(ValidationError):
        GenerationUnit(component="Domain", files=[])


def test_file_edit_discriminates_all_operations() -> None:
    adapter: TypeAdapter[FileEdit] = TypeAdapter(FileEdit)

    add = adapter.validate_python(
        {"op": "add", "path": "src/todo/new.py", "content": "value = 1\n"}
    )
    replace = adapter.validate_python(
        {
            "op": "replace",
            "path": "README.md",
            "content": "new\n",
            "expected_sha256": "a" * 64,
        }
    )
    delete = adapter.validate_python(
        {"op": "delete", "path": "src/todo/old.py", "expected_sha256": "B" * 64}
    )

    assert isinstance(add, AddFile)
    assert isinstance(replace, ReplaceFile)
    assert isinstance(delete, DeleteFile)
    assert delete.expected_sha256 == "b" * 64


@pytest.mark.parametrize(
    "edit",
    [
        {"op": "add", "path": "src/todo/new.py", "content": "x", "unexpected": True},
        {
            "op": "replace",
            "path": "src/todo/current.py",
            "content": "x",
            "expected_sha256": "short",
        },
        {"op": "delete", "path": "src/todo/old.py", "expected_sha256": "g" * 64},
        {"op": "move", "path": "src/todo/old.py"},
    ],
)
def test_file_edit_rejects_ambiguous_or_malformed_payloads(edit: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(FileEdit).validate_python(edit)


def test_all_contract_models_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra"):
        GeneratedFile.model_validate({"path": "src/todo/app.py", "content": "", "untrusted": True})
    with pytest.raises(ValidationError, match="extra"):
        CodeFinding.model_validate(
            {
                "rule": "syntax",
                "severity": "error",
                "message": "invalid source",
                "ignored": True,
            }
        )


def test_a_uvicorn_server_listens_on_every_interface_and_on_its_port() -> None:
    """Found in the tic-tac-toe walkthrough: `uvicorn app:app` binds 127.0.0.1:8000 by default;
    in the container P6's probe was refused, and after the port changed to 8001 the server
    still listened on 8000. The container command states both."""
    from aise.phases.codegen.models import served_entrypoint

    assert served_entrypoint(["uvicorn", "tictactoe.service.app:app"], 8001) == [
        "uvicorn",
        "tictactoe.service.app:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8001",
    ]


def test_explicit_options_and_other_entrypoints_are_kept() -> None:
    from aise.phases.codegen.models import served_entrypoint

    given = ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9000"]

    assert served_entrypoint(given, 9000) == given
    assert served_entrypoint(["todo"], None) == ["todo"]


def test_the_approved_plan_keeps_its_entrypoint() -> None:
    """Changing the stored plan changed its fingerprint and made every test plan stale (the
    first version of this fix, tic-tac-toe walkthrough)."""
    from aise.phases.codegen.models import RuntimeSpec

    spec = RuntimeSpec(entrypoint=["uvicorn", "app:app"], port=8001)

    assert spec.entrypoint == ["uvicorn", "app:app"]
