from aise.core.types import Attempt, Message, ModelRole


class AgentError(Exception):
    """Base class for all agent-core errors."""


class ModelUnavailableError(AgentError):
    def __init__(self, role: ModelRole, attempts: list[Attempt]) -> None:
        self.role = role
        self.attempts = attempts
        tried = "; ".join(f"{a.model} ({a.reason})" for a in attempts)
        super().__init__(f"no model available for role '{role}': {tried}")


class MaxStepsExceededError(AgentError):
    def __init__(self, agent: str, max_steps: int, transcript: list[Message]) -> None:
        self.agent = agent
        self.max_steps = max_steps
        self.transcript = transcript
        super().__init__(f"agent '{agent}' did not finish within {max_steps} steps")


class PromptNotFoundError(AgentError):
    pass


class PromptVariableError(AgentError):
    pass


class StructuredOutputError(AgentError):
    def __init__(self, agent: str, raw_output: str, errors: str) -> None:
        self.agent = agent
        self.raw_output = raw_output
        self.errors = errors
        super().__init__(f"agent '{agent}' did not return valid structured output: {errors}")
