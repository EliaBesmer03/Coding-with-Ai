from pathlib import Path

import pytest
from pydantic import ValidationError

from aise.core import ModelRole
from aise.core.config import load_models_config

PROJECT_CONFIG = Path(__file__).parents[2] / "config" / "models.toml"


def test_project_config_defines_a_chain_for_every_role() -> None:
    config = load_models_config(PROJECT_CONFIG)

    for role in ModelRole:
        assert config.chain(role), f"no models configured for {role}"


def test_limits_are_read_from_file(tmp_path: Path) -> None:
    path = tmp_path / "models.toml"
    path.write_text(
        """
        [roles.reasoning]
        chain = ["anthropic/a"]
        [roles.coding]
        chain = ["anthropic/a"]
        [roles.fast]
        chain = ["anthropic/a"]
        [limits]
        timeout_s = 5
        retries_per_model = 0
        """
    )

    config = load_models_config(path)

    assert config.limits.timeout_s == 5
    assert config.limits.retries_per_model == 0


def test_config_without_a_chain_for_some_role_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "models.toml"
    path.write_text('[roles.reasoning]\nchain = ["anthropic/a"]\n')

    with pytest.raises(ValidationError, match="coding"):
        load_models_config(path)


def test_empty_chain_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "models.toml"
    path.write_text(
        '[roles.reasoning]\nchain = []\n[roles.coding]\nchain = ["a/b"]\n'
        '[roles.fast]\nchain = ["a/b"]\n'
    )

    with pytest.raises(ValidationError):
        load_models_config(path)


def test_model_params_are_read_per_model(tmp_path: Path) -> None:
    path = tmp_path / "models.toml"
    path.write_text(
        """
        [roles.reasoning]
        chain = ["ollama_chat/local"]
        [roles.coding]
        chain = ["ollama_chat/local"]
        [roles.fast]
        chain = ["ollama_chat/local"]
        [model_params."ollama_chat/local"]
        think = false
        """
    )

    config = load_models_config(path)

    assert config.params("ollama_chat/local") == {"think": False}
    assert config.params("anthropic/other") == {}


def test_a_role_can_override_model_params(tmp_path: Path) -> None:
    """Coding and test work need more reasoning than summaries on the same model (habit-
    tracker walkthrough: low effort for every role produced repeated detail errors)."""
    path = tmp_path / "models.toml"
    path.write_text(
        """
        [roles.reasoning]
        chain = ["m"]
        [roles.coding]
        chain = ["m"]
        params = { reasoning_effort = "medium" }
        [roles.fast]
        chain = ["m"]
        [model_params."m"]
        reasoning_effort = "low"
        max_tokens = 10
        """
    )

    config = load_models_config(path)

    assert config.params("m", ModelRole.CODING) == {"reasoning_effort": "medium", "max_tokens": 10}
    assert config.params("m", ModelRole.FAST) == {"reasoning_effort": "low", "max_tokens": 10}
    assert config.params("m") == {"reasoning_effort": "low", "max_tokens": 10}
