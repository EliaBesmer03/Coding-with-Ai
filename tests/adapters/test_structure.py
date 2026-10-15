from pathlib import Path

import pytest

from aise.adapters import Attribute, ClassModel, CodeModel, Function, Import, Param
from aise.adapters.python import PythonAdapter


@pytest.fixture
def model(todo_files: dict[str, str]) -> CodeModel:
    return PythonAdapter().code_model(todo_files)


def cls(model: CodeModel, name: str) -> ClassModel:
    found = model.find_class(name)
    assert found is not None, name
    return found


def method(model: CodeModel, qualname: str) -> Function:
    class_name, name = qualname.split(".")
    return next(m for m in cls(model, class_name).methods if m.name == name)


def attribute(model: CodeModel, class_name: str, name: str) -> Attribute:
    return next(a for a in cls(model, class_name).attributes if a.name == name)


def test_only_source_modules_are_modelled_with_dotted_names(model: CodeModel) -> None:
    assert [(m.path, m.name) for m in model.modules] == [
        ("src/todo/__init__.py", "todo"),
        ("src/todo/cli.py", "todo.cli"),
        ("src/todo/model.py", "todo.model"),
        ("src/todo/repository.py", "todo.repository"),
        ("src/todo/service.py", "todo.service"),
        ("src/todo/util.py", "todo.util"),
    ]


def test_imports_are_resolved_and_marked_internal(model: CodeModel) -> None:
    service = next(m for m in model.modules if m.name == "todo.service")

    header = [i for i in service.imports if i.line <= 10]

    assert header == [
        Import(module="__future__", names=["annotations"], internal=False, line=3),
        Import(module="logging", names=[], internal=False, line=5),
        Import(module="todo", names=["util"], internal=True, line=7),
        Import(module="todo.model", names=["Task"], internal=True, line=8),
        Import(module="todo.repository", names=["TaskRepository"], internal=True, line=9),
        Import(module="todo.util", names=["slug"], internal=True, line=10),
    ]


def test_local_import_inside_a_function_is_recorded(model: CodeModel) -> None:
    service = next(m for m in model.modules if m.name == "todo.service")

    assert (
        Import(module="todo.repository", names=["InMemoryTaskRepository"], internal=True, line=61)
        in service.imports
    )


def test_classes_carry_module_qualname_line_and_flags(model: CodeModel) -> None:
    task = cls(model, "Task")
    repository = cls(model, "TaskRepository")
    priority = cls(model, "Priority")

    assert (task.qualname, task.module, task.line) == ("todo.model.Task", "todo.model", 16)
    assert task.is_dataclass and not task.is_abstract and not task.is_enum
    assert repository.is_abstract
    assert priority.is_enum
    assert cls(model, "InMemoryTaskRepository").bases == ["todo.repository.TaskRepository"]


def test_dataclass_fields_are_instance_attributes(model: CodeModel) -> None:
    assert [(a.name, a.annotation, a.scope) for a in cls(model, "Task").attributes] == [
        ("title", "str", "instance"),
        ("done", "bool", "instance"),
        ("priority", "Priority", "instance"),
        ("tags", "list[str]", "instance"),
    ]


def test_class_and_instance_attributes_of_a_regular_class(model: CodeModel) -> None:
    service = cls(model, "TaskService")

    assert [(a.name, a.annotation, a.scope, a.visibility) for a in service.attributes] == [
        ("max_tasks", "int", "class", "public"),
        ("repo", "TaskRepository", "instance", "public"),
        ("history", "list[Task]", "instance", "public"),
        ("_last", "Task | None", "instance", "protected"),
    ]


def test_private_and_unannotated_attributes(model: CodeModel) -> None:
    repo = cls(model, "InMemoryTaskRepository")

    assert attribute(model, "InMemoryTaskRepository", "_tasks").annotation == "dict[int, Task]"
    next_id = attribute(model, "InMemoryTaskRepository", "__next_id")
    assert (next_id.annotation, next_id.visibility) == (None, "private")
    assert [a.name for a in repo.attributes] == ["_tasks", "__next_id"]


def test_enum_members_are_class_attributes(model: CodeModel) -> None:
    assert [(a.name, a.scope) for a in cls(model, "Priority").attributes] == [
        ("LOW", "class"),
        ("HIGH", "class"),
    ]


def test_methods_carry_kind_params_returns_decorators_and_lines(model: CodeModel) -> None:
    add = method(model, "TaskService.add")
    normalise = method(model, "TaskService.normalise")
    count = method(model, "TaskService.count")
    export = method(model, "TaskService.export")

    assert (add.qualname, add.kind, add.line) == ("TaskService.add", "method", 25)
    assert add.params == [Param(name="title", annotation="str")]
    assert add.returns == "Task"
    assert (normalise.kind, normalise.decorators) == ("staticmethod", ["staticmethod"])
    assert normalise.params == [Param(name="title", annotation="str")]
    assert count.kind == "property"
    assert export.is_async
    assert export.params == [Param(name="done_only", annotation="bool")]
    assert method(model, "TaskService.__init__").visibility == "public"


def test_abstract_methods_keep_their_decorator(model: CodeModel) -> None:
    save = method(model, "TaskRepository.save")

    assert save.decorators == ["abstractmethod"]
    assert save.params == [Param(name="task", annotation="Task")]


def test_module_functions(model: CodeModel) -> None:
    service = next(m for m in model.modules if m.name == "todo.service")

    assert [(f.name, f.kind, f.visibility, f.returns) for f in service.functions] == [
        ("_audit", "function", "protected", "None"),
        ("create_service", "function", "public", "TaskService"),
    ]
    assert service.functions[0].params == [Param(name="task", annotation="'Task'")]


def test_variadic_parameters_keep_their_stars() -> None:
    files = {"src/pkg/mod.py": "def f(a, *args: int, b=1, **kwargs: str) -> None: ...\n"}

    [function] = PythonAdapter().code_model(files).modules[0].functions

    assert [p.name for p in function.params] == ["a", "*args", "b", "**kwargs"]
    assert function.params[1].annotation == "int"


def test_syntax_error_becomes_an_issue_and_other_files_are_kept(
    todo_files: dict[str, str],
) -> None:
    files = {**todo_files, "src/todo/broken.py": "def ok():\n    pass\n\ndef broken(:\n"}

    model = PythonAdapter().code_model(files)

    [issue] = model.issues
    assert (issue.path, issue.line) == ("src/todo/broken.py", 4)
    assert model.find_class("TaskService") is not None


def test_analysed_code_is_never_executed(tmp_path: Path) -> None:
    marker = tmp_path / "executed.txt"
    files = {
        "src/evil/__init__.py": f"open({str(marker)!r}, 'w').write('ran')\n",
        "src/evil/mod.py": (
            f"import os\nos.system('touch {marker}')\nclass X:\n    open({str(marker)!r}, 'w')\n"
        ),
    }

    PythonAdapter().code_model(files)

    assert not marker.exists()
