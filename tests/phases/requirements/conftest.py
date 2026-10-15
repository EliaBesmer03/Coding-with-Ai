import json
from pathlib import Path

from pydantic import BaseModel

from aise.adapters.python import PythonAdapter
from aise.core import AgentRunner, Completion, Message, ScriptedLLM
from aise.store import Author, Workspace
from aise.workflow import PhaseContext

DESCRIPTION = "A todo app. I want to add tasks, complete them and delete them."
AGENT = Author(kind="agent", name="requirements-agent")


def says(model: BaseModel) -> Completion:
    return Completion(
        message=Message(role="assistant", content=json.dumps(model.model_dump())), model="scripted"
    )


def context(
    tmp_path: Path, llm: ScriptedLLM, conversation: list[Message] | None = None
) -> PhaseContext:
    workspace_root = tmp_path / "todo"
    workspace = (
        Workspace.open(workspace_root)
        if workspace_root.exists()
        else Workspace.create(workspace_root, name="Todo", description=DESCRIPTION)
    )
    return PhaseContext(
        workspace=workspace,
        runner=AgentRunner(llm),
        adapter=PythonAdapter(),
        conversation=conversation or [],
        author=AGENT,
    )
