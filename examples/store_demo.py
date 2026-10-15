"""artifact-store in action: a todo workspace with requirements, a traced design and history.

Run from the project root:  uv run python examples/store_demo.py
Everything happens in a temporary directory that is removed afterwards.
"""

import tempfile
from pathlib import Path

from aise.store import Author, FileChange, Workspace
from aise.store.requirements import Requirement, RequirementsDoc

ANALYST = Author(kind="agent", name="requirements-agent")
DESIGNER = Author(kind="agent", name="design-agent")

REQUIREMENTS = RequirementsDoc(
    project="todo-app",
    requirements=[
        Requirement(
            id="REQ-1",
            title="Add a task",
            type="functional",
            priority="must",
            acceptance=["An empty title is rejected"],
        ),
        Requirement(id="REQ-2", title="Mark a task as done", type="functional", priority="must"),
    ],
    open_questions=["Should deleted tasks be recoverable?"],
)

CLASS_DIAGRAM = """\
classDiagram
  class TaskService {
    +add(title) Task
    +complete(id)
  }
  %% @trace TaskService -> REQ-1, REQ-2
  class Task {
    +title: str
    +done: bool
  }
  %% @trace Task -> REQ-1
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace.create(Path(tmp) / "todo", name="Todo App", description="A todo list")
        ws.save_requirements(REQUIREMENTS, ANALYST, "Draft requirements from the description")
        ws.save(
            [FileChange(path="design/class.mmd", content=CLASS_DIAGRAM)],
            DESIGNER,
            "Class diagram for task management",
        )

        index = ws.trace_index()
        print("where('REQ-1'):")
        for ref in index.where("REQ-1"):
            print(f"  {ref.path}:{ref.line}  {ref.element}")
        print("uncovered:")
        for gap in index.uncovered():
            print(f"  {gap.id} missing {', '.join(gap.missing)}")
        print("history:")
        for commit in ws.history():
            print(f"  {commit.sha[:8]}  {commit.author.name:<18} {commit.reason}  {commit.files}")


if __name__ == "__main__":
    main()
