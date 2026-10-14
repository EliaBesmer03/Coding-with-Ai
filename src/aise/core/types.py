"""Provider-independent types shared by the LLM client, the runner and the test double."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class ModelRole(StrEnum):
    REASONING = "reasoning"
    CODING = "coding"
    FAST = "fast"


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: str  # raw JSON as produced by the model; validated by the runner


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = []
    tool_call_id: str | None = None


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema of the arguments


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Attempt(BaseModel):
    """A model in the chain that did not produce the completion, and why."""

    model: str
    reason: str


class Completion(BaseModel):
    message: Message
    model: str
    usage: Usage = Usage()
    failed_attempts: list[Attempt] = []


class LLMClient(Protocol):
    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion: ...


class Tool(BaseModel):
    """An action an agent may call; args are validated against `args` before `handler` runs."""

    name: str
    description: str
    args: type[BaseModel]
    handler: Callable[[Any], Awaitable[str]]

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters=self.args.model_json_schema(),
        )


class AgentSpec(BaseModel):
    name: str
    prompt: str
    role: ModelRole
    tools: list[Tool] = []
    max_steps: int = 12


class StepUsage(BaseModel):
    """Accounting for one model call."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    duration_s: float


class AgentResult(BaseModel):
    run_id: str
    output: str
    messages: list[Message]
    steps: list[StepUsage] = []

    @property
    def prompt_tokens(self) -> int:
        return sum(step.prompt_tokens for step in self.steps)

    @property
    def completion_tokens(self) -> int:
        return sum(step.completion_tokens for step in self.steps)


EventKind = Literal[
    "start", "model_call", "tool_call", "tool_result", "message", "fallback", "error", "finish"
]


class AgentEvent(BaseModel):
    run_id: str
    agent: str
    kind: EventKind
    payload: dict[str, Any] = {}
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


EventSink = Callable[[AgentEvent], None]
