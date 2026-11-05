import pytest
from pydantic import ValidationError

from aise.adapters import ProjectSpec


def test_existing_project_spec_construction_keeps_an_empty_required_env_default() -> None:
    spec = ProjectSpec(entrypoint=["python", "-m", "todo.cli"])

    assert spec.required_env == []


def test_project_spec_list_defaults_do_not_leak_between_instances() -> None:
    first = ProjectSpec(entrypoint=["python"])
    second = ProjectSpec(entrypoint=["python"])

    first.dependencies.append("fastapi")
    first.required_env.append("API_URL")

    assert second.dependencies == []
    assert second.required_env == []


@pytest.mark.parametrize(
    "required_env",
    [
        ["api_url"],
        ["API-URL"],
        ["API_URL=value"],
        ["API_URL", "API_URL"],
        [""],
    ],
)
def test_project_spec_rejects_invalid_required_environment_names(
    required_env: list[str],
) -> None:
    with pytest.raises(ValidationError, match=r"environment|required_env"):
        ProjectSpec(entrypoint=["python"], required_env=required_env)
