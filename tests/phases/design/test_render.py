import re
from pathlib import Path

import pytest

from aise.phases.design import element_index, render
from aise.phases.design.model import (
    Actor,
    Attribute,
    Component,
    DesignClass,
    DesignModel,
    Link,
    Node,
    Operation,
    Relation,
    Sequence,
    Step,
    UseCase,
)
from aise.store import FileChange, Workspace
from aise.store.requirements import render as render_requirements

from .conftest import AGENT, REQUIREMENTS, todo_model


def test_every_view_is_rendered() -> None:
    assert sorted(render(todo_model())) == [
        "design/class.mmd",
        "design/component.mmd",
        "design/deployment.mmd",
        "design/sequence-add-task.mmd",
        "design/sequence-complete-task.mmd",
        "design/use-case.mmd",
    ]


def test_rendering_is_deterministic_and_ignores_list_order() -> None:
    model = todo_model()
    shuffled = model.model_copy(deep=True)
    shuffled.classes.reverse()
    shuffled.use_cases.reverse()
    shuffled.relations.reverse()
    shuffled.components.reverse()
    assert render(model) == render(model.model_copy(deep=True))
    assert render(model) == render(shuffled)


def test_use_case_view() -> None:
    text = render(todo_model())["design/use-case.mmd"]
    assert text.startswith("flowchart LR\n")
    assert '  a_User(("User"))' in text
    assert '  UC_1(["UC-1: Add task"])' in text
    assert "  a_User --- UC_1" in text
    assert "  %% @trace UC-1 -> REQ-1" in text
    assert "  %% @trace UC-2 -> REQ-2" in text


def test_class_view() -> None:
    text = render(todo_model())["design/class.mmd"]
    assert text.startswith("classDiagram\n")
    assert (
        "  class Task {\n"
        "    <<entity>>\n"
        "    +id: int\n"
        "    +title: str\n"
        "    -done: bool\n"
        "    +complete()\n"
        "  }\n"
    ) in text
    assert "    +add(title: str) Task\n" in text
    assert "  TaskService ..> TaskRepository\n" in text
    assert '  TaskRepository "1" o-- "*" Task : stores\n' in text
    assert "  %% @trace Task -> REQ-1, REQ-2, UC-2\n" in text
    assert "  %% @trace TaskRepository -> UC-1, UC-2\n" in text  # via the sequences


def test_class_relations_point_the_right_way() -> None:
    model = DesignModel(
        classes=[DesignClass(name=n, stereotype="entity") for n in ("Base", "Sub", "Api", "Impl")],
        relations=[
            Relation(kind="inheritance", source="Sub", target="Base"),
            Relation(kind="realization", source="Impl", target="Api"),
            Relation(kind="composition", source="Base", target="Sub"),
            Relation(kind="association", source="Api", target="Base"),
        ],
    )
    text = render(model)["design/class.mmd"]
    assert "  Base <|-- Sub\n" in text
    assert "  Api <|.. Impl\n" in text
    assert "  Base *-- Sub\n" in text
    assert "  Api --> Base\n" in text


def test_sequence_view() -> None:
    text = render(todo_model())["design/sequence-complete-task.mmd"]
    assert text == (
        "sequenceDiagram\n"
        "  %% generated from design/design.json; edit the model, not this file\n"
        "  actor User\n"
        "  participant TaskService\n"
        "  participant TaskRepository\n"
        "  participant Task\n"
        "  User->>TaskService: complete(task_id)\n"
        "  TaskService->>TaskRepository: get(task_id)\n"
        "  TaskService->>Task: complete()\n"
        "  %% @trace complete-task -> UC-2\n"
    )


def test_sequence_step_kinds_and_conditions() -> None:
    model = DesignModel(
        sequences=[
            Sequence(
                name="s",
                use_case="UC-1",
                participants=["A"],
                steps=[
                    Step(source="A", target="B", message="go()", condition="valid"),
                    Step(source="B", target="A", message="ok", kind="return"),
                    Step(source="A", target="C", message="notify", kind="async"),
                    Step(source="A", target="A", message="think", kind="note"),
                ],
            )
        ]
    )
    text = render(model)["design/sequence-s.mmd"]
    assert "  participant B\n  participant C\n" in text  # undeclared participants are added
    assert "  A->>B: [valid] go()\n" in text
    assert "  B-->>A: ok\n" in text
    assert "  A-)C: notify\n" in text
    assert "  Note over A: think\n" in text


def test_component_view() -> None:
    text = render(todo_model())["design/component.mmd"]
    assert text.startswith("flowchart TB\n")
    assert '  c_Storage[("Storage · database · SQLite<br/>Task, TaskRepository")]' in text
    assert '  c_TodoCli["TodoCli · cli · Python<br/>TaskService"]' in text
    assert "  c_TodoCli --> c_Storage" in text
    assert "  %% @trace TodoCli -> class:TaskService" in text
    assert "  %% @trace Storage -> class:Task, class:TaskRepository" in text


def test_deployment_view() -> None:
    model = todo_model()
    model.nodes.append(Node(name="Cloud", kind="external", technology="REST"))
    model.nodes[0].connects_to = [Link(node="Cloud", protocol="HTTPS")]
    text = render(model)["design/deployment.mmd"]
    assert text.startswith("flowchart LR\n")
    assert '  subgraph n_Laptop["Laptop · host · Python 3.13"]' in text
    assert '    n_Laptop__TodoCli["TodoCli"]' in text
    assert '  n_Cloud["Cloud · external · REST"]' in text  # hosts nothing: a plain node
    assert '  n_Laptop -->|"HTTPS"| n_Cloud' in text
    assert "  %% @trace Laptop -> component:Storage, component:TodoCli" in text


HOSTILE = [
    'Evil" ]; click a call alert(1) %%',
    "%%{init: {'theme': 'dark'}}%%",
    "x\nclick UC_1 call evil()",
    "classDef red fill:#f00",
    "style a_User fill:#f00; linkStyle 0 stroke:red",
    "end",
]


def hostile_model(text: str) -> DesignModel:
    return DesignModel(
        actors=[Actor(name=text)],
        use_cases=[UseCase(id="UC-1", name=text, actors=[text], requirements=["REQ-1"])],
        classes=[
            DesignClass(
                name=text,
                stereotype="entity",
                attributes=[Attribute(name=text, type=text)],
                operations=[Operation(name=text, returns=text)],
            )
        ],
        relations=[Relation(kind="association", source=text, target=text, label=text)],
        sequences=[
            Sequence(
                name=text,
                use_case="UC-1",
                participants=[text],
                steps=[Step(source=text, target=text, message=text, condition=text)],
            )
        ],
        components=[Component(name=text, kind="service", classes=[text], technology=text)],
        nodes=[Node(name=text, kind="host", hosts=[text], technology=text)],
    )


@pytest.mark.parametrize("text", HOSTILE)
def test_model_text_cannot_inject_mermaid_statements(text: str) -> None:
    for path, view in render(hostile_model(text)).items():
        assert path.count("/") == 1 and path.endswith(".mmd")
        lines = view.splitlines()
        assert lines[0] in ("flowchart LR", "flowchart TB", "classDiagram", "sequenceDiagram")
        for line in lines[1:]:
            statement = line.strip()
            assert "%%{" not in line
            if statement.startswith("%%"):
                assert statement.startswith(("%% @trace ", "%% generated")), line
                continue
            first = statement.split(" ")[0].lower()
            assert first not in {"click", "classdef", "style", "linkstyle", "end"} or (
                statement == "end" and "subgraph" in view
            ), line


def test_identifiers_are_reduced_to_safe_characters() -> None:
    model = DesignModel(
        classes=[
            DesignClass(name="Task Item-2", stereotype="entity"),
            DesignClass(name="9lives", stereotype="value"),
        ],
    )
    text = render(model)["design/class.mmd"]
    assert "  class Task_Item_2 {" in text
    assert "  class _9lives {" in text


def test_only_names_that_start_statements_get_a_keyword_suffix() -> None:
    model = DesignModel(
        classes=[
            DesignClass(
                name="Note",
                stereotype="entity",
                attributes=[Attribute(name="end", type="str")],
                operations=[Operation(name="click")],
            )
        ]
    )
    text = render(model)["design/class.mmd"]
    assert "  class Note_ {\n    <<entity>>\n    +end: str\n    +click()\n" in text


def test_sequence_file_names_are_slugs_and_unique() -> None:
    model = DesignModel(
        sequences=[
            Sequence(name="Log In!", use_case="UC-1"),
            Sequence(name="log-in", use_case="UC-2"),
            Sequence(name="../..", use_case="UC-3"),
        ]
    )
    assert sorted(p for p in render(model) if "sequence" in p) == [
        "design/sequence-log-in-2.mmd",
        "design/sequence-log-in.mmd",
        "design/sequence-sequence.mmd",
    ]


def test_invalid_ids_are_left_out_of_trace_tags() -> None:
    model = todo_model()
    model.use_cases[0].requirements = ["REQ-1", "req one", "UC-x"]
    text = render(model)["design/use-case.mmd"]
    assert "  %% @trace UC-1 -> REQ-1\n" in text


def test_saved_views_are_reachable_through_the_trace_index(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")
    files = {"requirements.md": render_requirements(REQUIREMENTS), **render(todo_model())}
    ws.save([FileChange(path=p, content=c) for p, c in files.items()], AGENT, "design")
    index = ws.trace_index()
    req1 = {ref.element for ref in index.where("REQ-1")}
    assert {"use-case:UC-1", "class:Task", "class:TaskService"} <= req1
    assert "sequence-complete-task:complete-task" in {r.element for r in index.where("UC-2")}
    assert index.issues == []
    assert index.dangling() == []


def test_element_index_maps_mermaid_ids_to_element_addresses() -> None:
    model = todo_model()
    index = element_index(model)
    assert sorted(index) == sorted(render(model))
    assert index["design/use-case.mmd"] == {
        "a_User": "actor:User",
        "UC_1": "UC-1",
        "UC_2": "UC-2",
    }
    assert index["design/class.mmd"] == {
        "Task": "class:Task",
        "TaskRepository": "class:TaskRepository",
        "TaskService": "class:TaskService",
    }
    assert index["design/sequence-add-task.mmd"] == {
        "User": "actor:User",
        "TaskService": "class:TaskService",
        "TaskRepository": "class:TaskRepository",
    }
    assert index["design/component.mmd"] == {
        "c_Storage": "component:Storage",
        "c_TodoCli": "component:TodoCli",
    }
    assert index["design/deployment.mmd"] == {
        "n_Laptop": "node:Laptop",
        "n_Laptop__Storage": "component:Storage",
        "n_Laptop__TodoCli": "component:TodoCli",
    }


def test_every_index_id_appears_in_its_view() -> None:
    model = todo_model()
    views = render(model)
    for path, ids in element_index(model).items():
        for mermaid_id in ids:
            assert re.search(rf"\b{re.escape(mermaid_id)}\b", views[path]), (path, mermaid_id)
