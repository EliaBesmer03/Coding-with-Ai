from pydantic import BaseModel

from aise.core import Tool, ToolCall
from aise.core.tools import execute_tool_call


class AddArgs(BaseModel):
    a: int
    b: int


async def add(args: AddArgs) -> str:
    return str(args.a + args.b)


async def explode(args: AddArgs) -> str:
    raise RuntimeError("disk full")


ADD = Tool(name="add", description="Add two integers", args=AddArgs, handler=add)


def test_spec_exposes_args_model_as_json_schema() -> None:
    spec = ADD.spec()

    assert spec.name == "add"
    assert spec.description == "Add two integers"
    assert spec.parameters["properties"].keys() == {"a", "b"}
    assert spec.parameters["required"] == ["a", "b"]


async def test_valid_call_runs_handler_with_validated_args() -> None:
    outcome = await execute_tool_call(
        {"add": ADD}, ToolCall(id="1", name="add", arguments='{"a": 2, "b": 3}')
    )

    assert outcome.ok
    assert outcome.content == "5"


async def test_unknown_tool_is_reported_with_available_tools() -> None:
    outcome = await execute_tool_call({"add": ADD}, ToolCall(id="1", name="mul", arguments="{}"))

    assert not outcome.ok
    assert "unknown tool 'mul'" in outcome.content
    assert "add" in outcome.content


async def test_malformed_json_arguments_are_reported() -> None:
    outcome = await execute_tool_call({"add": ADD}, ToolCall(id="1", name="add", arguments="{a: 2"))

    assert not outcome.ok
    assert "invalid arguments for 'add'" in outcome.content


async def test_arguments_failing_validation_are_reported() -> None:
    outcome = await execute_tool_call(
        {"add": ADD}, ToolCall(id="1", name="add", arguments='{"a": "two", "b": 3}')
    )

    assert not outcome.ok
    assert "invalid arguments for 'add'" in outcome.content
    assert "a" in outcome.content


async def test_empty_arguments_are_treated_as_empty_object() -> None:
    class NoArgs(BaseModel):
        pass

    async def ping(args: NoArgs) -> str:
        return "pong"

    tool = Tool(name="ping", description="Ping", args=NoArgs, handler=ping)

    outcome = await execute_tool_call({"ping": tool}, ToolCall(id="1", name="ping", arguments=""))

    assert outcome.ok
    assert outcome.content == "pong"


async def test_handler_exception_is_reported_not_raised() -> None:
    broken = Tool(name="add", description="Add", args=AddArgs, handler=explode)

    outcome = await execute_tool_call(
        {"add": broken}, ToolCall(id="1", name="add", arguments='{"a": 1, "b": 1}')
    )

    assert not outcome.ok
    assert "RuntimeError: disk full" in outcome.content
