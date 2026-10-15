from pathlib import Path

from aise.adapters.python import PythonAdapter
from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.store.requirements import Requirement, RequirementsDoc


def test_tags_attach_to_the_next_definition_across_decorators(todo_files: dict[str, str]) -> None:
    tags = PythonAdapter().extract("src/todo/model.py", todo_files["src/todo/model.py"])

    assert tags == [
        ("Task", 14, ["class:Task"]),
        ("Task.complete", 22, ["REQ-2"]),  # trailing comment on the def line
    ]


def test_method_tags_get_class_qualified_names(todo_files: dict[str, str]) -> None:
    tags = PythonAdapter().extract("src/todo/service.py", todo_files["src/todo/service.py"])

    assert tags == [
        ("TaskService", 15, ["class:TaskService"]),
        ("TaskService.add", 24, ["UC-1", "REQ-1"]),
        ("TaskService.complete", 35, ["UC-2"]),
    ]


def test_test_functions_are_elements(todo_files: dict[str, str]) -> None:
    tags = PythonAdapter().extract("tests/test_service.py", todo_files["tests/test_service.py"])

    assert [(element, ids) for element, _, ids in tags] == [
        ("test_add_task", ["UC-1", "REQ-1"]),
        ("test_empty_title_is_rejected", ["REQ-1"]),
        ("test_complete_task", ["UC-2", "REQ-2"]),
    ]


def test_tags_in_strings_are_ignored_and_module_tags_have_no_element() -> None:
    text = (
        "# @trace -> NFR-1\n"
        '"""Docstring mentioning # @trace -> REQ-9 must not count."""\n'
        "\n"
        "x = '@trace -> REQ-8'\n"
        "\n"
        "# @trace -> REQ-1\n"
        "\n"
        "# a separating comment\n"
        "def f() -> None: ...\n"
    )

    assert PythonAdapter().extract("src/m.py", text) == [
        (None, 1, ["NFR-1"]),
        ("f", 6, ["REQ-1"]),
    ]


def test_a_tag_followed_by_code_is_module_level() -> None:
    text = "# @trace -> REQ-1\nx = 1\n\ndef f() -> None: ...\n"

    assert PythonAdapter().extract("src/m.py", text) == [(None, 1, ["REQ-1"])]


def test_malformed_tag_is_returned_with_no_ids_so_the_store_reports_it() -> None:
    assert PythonAdapter().extract("src/m.py", "# @trace REQ-1\ndef f(): ...\n") == [("f", 1, [])]


def test_untokenizable_file_returns_no_tags() -> None:
    assert PythonAdapter().extract("src/m.py", '# @trace -> REQ-1\ns = """unterminated\n') == []


def test_unparsable_but_tokenizable_file_keeps_tags_without_elements() -> None:
    text = "# @trace -> REQ-1\ndef broken() -> :\n    pass\n"  # tokenizes, does not parse

    assert PythonAdapter().extract("src/m.py", text) == [(None, 1, ["REQ-1"])]


def test_workspace_with_python_extractor_traces_code_and_tests(
    tmp_path: Path, todo_files: dict[str, str]
) -> None:
    adapter = PythonAdapter()
    ws = Workspace.create(
        tmp_path / "ws",
        name="Todo",
        description="todo",
        extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
    )
    agent = Author(kind="agent", name="test")
    ws.save_requirements(
        RequirementsDoc(
            project="todo",
            requirements=[
                Requirement(id="REQ-1", title="Add", type="functional", priority="must"),
                Requirement(id="REQ-2", title="Complete", type="functional", priority="must"),
            ],
        ),
        agent,
        "requirements",
    )
    design = {
        "design/use-case.mmd": (
            "flowchart LR\n  %% @trace UC-1 -> REQ-1\n  %% @trace UC-2 -> REQ-2\n"
        ),
        "design/class.mmd": (
            "classDiagram\n  %% @trace Task -> REQ-1, REQ-2\n  %% @trace TaskService -> REQ-1\n"
        ),
    }
    ws.save(
        [FileChange(path=p, content=c) for p, c in {**todo_files, **design}.items()], agent, "all"
    )

    index = ws.trace_index()

    assert [(r.kind, r.element) for r in index.where("REQ-2")] == [
        (ArtifactKind.DIAGRAM, "use-case:UC-2"),
        (ArtifactKind.DIAGRAM, "class:Task"),
        (ArtifactKind.CODE, "Task.complete"),
        (ArtifactKind.TEST, "test_complete_task"),
    ]
    assert index.dangling() == []
    assert index.issues == []
    assert index.uncovered() == []
