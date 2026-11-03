from aise.phases.design.model import (
    Actor,
    Attribute,
    Component,
    Decision,
    DesignClass,
    DesignModel,
    Link,
    Node,
    Operation,
    Parameter,
    Relation,
    Sequence,
    Step,
    UseCase,
)
from aise.store import Author
from aise.store.requirements import Requirement, RequirementsDoc

AGENT = Author(kind="agent", name="design-agent")

REQUIREMENTS = RequirementsDoc(
    project="todo",
    requirements=[
        Requirement(
            id="REQ-1", title="Add a task", type="functional", priority="must", acceptance=["ok"]
        ),
        Requirement(
            id="REQ-2",
            title="Complete a task",
            type="functional",
            priority="must",
            acceptance=["ok"],
        ),
        Requirement(
            id="NFR-1",
            title="Answers within 1 s",
            type="non-functional",
            priority="should",
            acceptance=["ok"],
        ),
    ],
)


def todo_model() -> DesignModel:
    """A small, consistent design for REQUIREMENTS (no check findings)."""
    return DesignModel(
        actors=[Actor(name="User", description="Person managing their tasks")],
        use_cases=[
            UseCase(id="UC-1", name="Add task", actors=["User"], requirements=["REQ-1"]),
            UseCase(id="UC-2", name="Complete task", actors=["User"], requirements=["REQ-2"]),
        ],
        classes=[
            DesignClass(
                name="Task",
                stereotype="entity",
                attributes=[
                    Attribute(name="id", type="int"),
                    Attribute(name="title", type="str"),
                    Attribute(name="done", type="bool", visibility="private"),
                ],
                operations=[Operation(name="complete")],
                requirements=["REQ-1", "REQ-2"],
            ),
            DesignClass(
                name="TaskService",
                stereotype="service",
                operations=[
                    Operation(
                        name="add", parameters=[Parameter(name="title", type="str")], returns="Task"
                    ),
                    Operation(name="complete", parameters=[Parameter(name="task_id", type="int")]),
                ],
                requirements=["REQ-1", "REQ-2"],
            ),
            DesignClass(
                name="TaskRepository",
                stereotype="repository",
                operations=[
                    Operation(name="save", parameters=[Parameter(name="task", type="Task")]),
                    Operation(
                        name="get",
                        parameters=[Parameter(name="task_id", type="int")],
                        returns="Task",
                    ),
                ],
            ),
        ],
        relations=[
            Relation(kind="dependency", source="TaskService", target="TaskRepository"),
            Relation(
                kind="aggregation",
                source="TaskRepository",
                target="Task",
                label="stores",
                source_multiplicity="1",
                target_multiplicity="*",
            ),
        ],
        sequences=[
            Sequence(
                name="add-task",
                use_case="UC-1",
                participants=["User", "TaskService", "TaskRepository"],
                steps=[
                    Step(source="User", target="TaskService", message="add(title)"),
                    Step(source="TaskService", target="TaskRepository", message="save(task)"),
                    Step(source="TaskService", target="User", message="task", kind="return"),
                ],
            ),
            Sequence(
                name="complete-task",
                use_case="UC-2",
                participants=["User", "TaskService", "TaskRepository", "Task"],
                steps=[
                    Step(source="User", target="TaskService", message="complete(task_id)"),
                    Step(source="TaskService", target="TaskRepository", message="get(task_id)"),
                    Step(source="TaskService", target="Task", message="complete()"),
                ],
            ),
        ],
        components=[
            Component(
                name="TodoCli",
                kind="cli",
                classes=["TaskService"],
                depends_on=["Storage"],
                technology="Python",
            ),
            Component(
                name="Storage",
                kind="database",
                classes=["Task", "TaskRepository"],
                technology="SQLite",
            ),
        ],
        nodes=[
            Node(
                name="Laptop",
                kind="host",
                hosts=["TodoCli", "Storage"],
                technology="Python 3.13",
            ),
        ],
        decisions=[
            Decision(
                id="D-1",
                title="Task is an entity",
                context="Tasks have an identity and change state",
                decision="Model Task as an entity with an id",
                alternatives=["Value object"],
                elements=["class:Task"],
                requirements=["REQ-2"],
            ),
        ],
    )


__all__ = ["AGENT", "REQUIREMENTS", "Link", "todo_model"]
