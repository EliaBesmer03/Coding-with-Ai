import tomllib
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, Field, model_validator

from aise.core.types import ModelRole

DEFAULT_CONFIG_PATH = Path("config/models.toml")


class RoleConfig(BaseModel):
    chain: list[str] = Field(min_length=1)
    params: dict[str, Any] = {}  # per-role LiteLLM kwargs, applied over the model's params


class Limits(BaseModel):
    timeout_s: float = 120
    retries_per_model: int = Field(default=2, ge=0)
    structured_repair_retries: int = Field(default=2, ge=0)
    cooldown_s: float = Field(default=300, ge=0)  # skip a model this long after it failed
    # independent model calls of one phase (one per test file or component) run concurrently
    parallel_calls: int = Field(default=4, ge=1)


class ModelsConfig(BaseModel):
    roles: dict[ModelRole, RoleConfig]
    limits: Limits = Limits()
    model_params: dict[str, dict[str, Any]] = {}  # extra LiteLLM kwargs per model

    @model_validator(mode="after")
    def _every_role_has_a_chain(self) -> Self:
        missing = [role.value for role in ModelRole if role not in self.roles]
        if missing:
            raise ValueError(f"no model chain configured for: {', '.join(missing)}")
        return self

    def chain(self, role: ModelRole) -> list[str]:
        return self.roles[role].chain

    def params(self, model: str, role: ModelRole | None = None) -> dict[str, Any]:
        role_params = self.roles[role].params if role is not None and role in self.roles else {}
        return {**self.model_params.get(model, {}), **role_params}


def load_models_config(path: Path = DEFAULT_CONFIG_PATH) -> ModelsConfig:
    return ModelsConfig.model_validate(tomllib.loads(path.read_text()))
