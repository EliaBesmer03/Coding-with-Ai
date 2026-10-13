"""Executes a model's tool call; every failure becomes an error result for the model."""

from dataclasses import dataclass

from pydantic import ValidationError

from aise.core.types import Tool, ToolCall


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    content: str


async def execute_tool_call(tools: dict[str, Tool], call: ToolCall) -> ToolOutcome:
    tool = tools.get(call.name)
    if tool is None:
        available = ", ".join(sorted(tools)) or "none"
        return ToolOutcome(
            False, f"ERROR: unknown tool '{call.name}'. Available tools: {available}"
        )

    try:
        args = tool.args.model_validate_json(call.arguments or "{}")
    except ValidationError as exc:
        return ToolOutcome(False, f"ERROR: invalid arguments for '{call.name}': {exc}")

    try:
        return ToolOutcome(True, await tool.handler(args))
    except Exception as exc:
        return ToolOutcome(False, f"ERROR: tool '{call.name}' failed: {type(exc).__name__}: {exc}")
