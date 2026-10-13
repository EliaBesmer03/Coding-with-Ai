from aise.core.types import Attempt, ModelRole


class AgentError(Exception):
    """Base class for all agent-core errors."""


class ModelUnavailableError(AgentError):
    def __init__(self, role: ModelRole, attempts: list[Attempt]) -> None:
        self.role = role
        self.attempts = attempts
        tried = "; ".join(f"{a.model} ({a.reason})" for a in attempts)
        super().__init__(f"no model available for role '{role}': {tried}")
