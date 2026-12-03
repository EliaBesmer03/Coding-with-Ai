from pathlib import Path

from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.store.requirements import Requirement, RequirementsDoc

AGENT = Author(kind="agent", name="design-agent")

REQUIREMENTS = RequirementsDoc(
    project="todo",
    requirements=[
        Requirement(id="REQ-1", title="Add a task", type="functional", priority="must"),
        Requirement(id="REQ-2", title="Mark a task as done", type="functional", priority="must"),
        Requirement(id="REQ-3", title="Delete a task", type="functional", priority="should"),
    ],
)

USE_CASES = """\
flowchart LR
  user((User))
  UC1([Add task])
  UC2([Complete task])
  user --> UC1
  user --> UC2
  %% @trace UC-1 -> REQ-1
  %% @trace UC-2 -> REQ-2
"""

CLASSES = """\
classDiagram
  class TaskService {
    +add(title)
    +complete(id)
  }
  %% @trace TaskService -> REQ-2, UC-1
  class Task
  %% @trace Task -> REQ-1
"""

SEQUENCE = """\
sequenceDiagram
  User->>TaskService: complete(id)
  %% @trace TaskService.complete -> UC-2, class:TaskService
"""


def traced_workspace(tmp_path: Path, extra: dict[str, str] | None = None) -> Workspace:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo app")
    ws.save_requirements(REQUIREMENTS, AGENT, "requirements")
    files = {
        "design/use-case.mmd": USE_CASES,
        "design/class.mmd": CLASSES,
        "design/sequence-complete-task.mmd": SEQUENCE,
        **(extra or {}),
    }
    ws.save([FileChange(path=p, content=c) for p, c in files.items()], AGENT, "design")
    return ws


def test_where_returns_tagged_diagram_elements_with_line(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    [ref] = index.where("REQ-2")[1:]  # [0] is the use case UC-2

    assert ref.path == "design/class.mmd"
    assert ref.kind is ArtifactKind.DIAGRAM
    assert ref.element == "class:TaskService"
    assert ref.line == 6


def test_where_lists_every_artefact_realising_an_id(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    elements = [ref.element for ref in index.where("UC-2")]

    assert elements == ["sequence-complete-task:TaskService.complete"]
    assert [ref.element for ref in index.where("REQ-2")] == [
        "use-case:UC-2",
        "class:TaskService",
    ]


def test_sequence_views_expose_canonical_sequence_aliases(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    assert "sequence:TaskService.complete" in index.known_ids()


def test_ids_of_an_element(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    assert index.ids_of("design/class.mmd", "class:TaskService") == ["REQ-2", "UC-1"]
    assert index.ids_of("design/class.mmd") == ["REQ-1", "REQ-2", "UC-1"]


def test_use_cases_are_defined_by_the_use_case_diagram(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    definition = index.definition("UC-1")

    assert definition is not None
    assert definition.path == "design/use-case.mmd"
    assert definition.line == 7
    assert index.definition("REQ-3") is not None
    assert index.definition("UC-9") is None


def test_well_traced_workspace_has_nothing_dangling(tmp_path: Path) -> None:
    index = traced_workspace(tmp_path).trace_index()

    assert index.dangling() == []
    assert index.issues == []


def test_design_decisions_are_defined_trace_ids(tmp_path: Path) -> None:
    design = Workspace.create(tmp_path / "design", name="Todo", description="todo app")
    design.save(
        [
            FileChange(
                path="design/design.json",
                content=(
                    '{\n  "decisions": [\n    {"id": "D-1", "title": "JSON"}\n  ],\n'
                    '  "nodes": [\n    {"name": "Laptop", "kind": "host"}\n  ],\n'
                    '  "components": [\n    {"name": "Database", "kind": "database"}\n  ]\n}\n'
                ),
            )
        ],
        AGENT,
        "design",
    )

    index = design.trace_index()

    assert "D-1" in index.known_ids()
    assert index.definition("D-1").element == "decision:D-1"
    assert "node:Laptop" in index.known_ids()
    assert index.definition("node:Laptop").element == "node:Laptop"
    assert "component:Database" in index.known_ids()
    assert index.definition("component:Database").element == "component:Database"


def test_a_class_named_like_a_mermaid_keyword_keeps_its_model_name(tmp_path: Path) -> None:
    # the diagram renders class Note as `Note_` ("note" starts a Mermaid statement); code that
    # traces to class:Note must still find it (notes showcase: a false drift finding)
    ws = traced_workspace(
        tmp_path,
        {
            "design/class.mmd": CLASSES + "  class Note_\n  %% @trace Note_ -> REQ-3\n",
            "src/note.py": "# @trace -> class:Note, REQ-3\nclass Note:\n    pass\n",
        },
    )

    index = ws.trace_index()

    assert "class:Note" in index.known_ids()
    assert index.dangling() == []


def test_tags_on_unknown_ids_or_elements_are_dangling(tmp_path: Path) -> None:
    ws = traced_workspace(
        tmp_path,
        {
            "design/activity-cleanup.mmd": (
                "flowchart TD\n  a --> b\n  %% @trace Cleanup -> REQ-99, class:Ghost, REQ-3\n"
            )
        },
    )

    [dangling] = ws.trace_index().dangling()

    assert dangling.element == "activity-cleanup:Cleanup"
    assert dangling.ids == ["REQ-99", "class:Ghost"]
    assert dangling.line == 3


def test_file_level_tags_ignore_html_and_jinja_comment_closers(tmp_path: Path) -> None:
    ws = traced_workspace(
        tmp_path,
        {
            "src/todo/page.html": (
                "<!-- @trace -> REQ-1 -->\n{# @trace -> REQ-2 #}\n<!-- @trace -> REQ-404 -->\n"
            )
        },
    )

    index = ws.trace_index()

    refs = [ref for ref in index.refs if ref.path == "src/todo/page.html"]
    assert [ref.ids for ref in refs] == [["REQ-1"], ["REQ-2"], ["REQ-404"]]
    assert index.issues == []
    assert [(ref.path, ref.ids) for ref in index.dangling()] == [
        ("src/todo/page.html", ["REQ-404"])
    ]


def test_malformed_tags_are_reported_not_ignored(tmp_path: Path) -> None:
    ws = traced_workspace(
        tmp_path,
        {
            "design/component.mmd": (
                "flowchart LR\n"
                "  %% @trace Api REQ-1\n"
                "  %% @trace Db -> \n"
                "  %% @trace Cache -> REQ-1, not an id\n"
            )
        },
    )

    issues = ws.trace_index().issues

    assert [(i.path, i.line) for i in issues] == [
        ("design/component.mmd", 2),
        ("design/component.mmd", 3),
        ("design/component.mmd", 4),
    ]


def test_broken_requirements_file_becomes_an_issue(tmp_path: Path) -> None:
    ws = traced_workspace(tmp_path)
    ws.save([FileChange(path="requirements.md", content="no front matter\n")], AGENT, "break")

    index = ws.trace_index()

    assert [(i.path, i.line) for i in index.issues] == [("requirements.md", 1)]
    assert index.definition("REQ-1") is None
    assert index.where("UC-1")  # diagrams still indexed


def test_files_lists_present_artefacts_by_kind(tmp_path: Path) -> None:
    ws = traced_workspace(tmp_path)
    (ws.root / "design" / "draft.mmd").write_text("flowchart LR\n")  # hand-made, uncommitted

    assert ws.files(ArtifactKind.DIAGRAM) == [
        "design/class.mmd",
        "design/draft.mmd",
        "design/sequence-complete-task.mmd",
        "design/use-case.mmd",
    ]
    assert ws.files(ArtifactKind.REQUIREMENTS) == ["requirements.md"]


def test_design_model_json_is_not_scanned_for_mermaid_tags(tmp_path: Path) -> None:
    model = "{\n%% @trace Ghost -> REQ-9\n}\n"
    ws = traced_workspace(tmp_path, {"design/design.json": model})
    index = ws.trace_index()
    assert "design/design.json" in ws.files(ArtifactKind.DIAGRAM)
    assert all(ref.path != "design/design.json" for ref in index.refs)
    assert all(issue.path != "design/design.json" for issue in index.issues)
