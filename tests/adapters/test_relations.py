from aise.adapters import CodeModel, Relation
from aise.adapters.python import PythonAdapter


def relations(model: CodeModel, kind: str) -> list[tuple[str, str, str | None, str]]:
    return [
        (r.source.split(".")[-1], r.target.split(".")[-1], r.multiplicity, r.via)
        for r in model.relations
        if r.kind == kind
    ]


def test_inheritance_between_project_classes(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    assert model.relations[0] == Relation(
        kind="inheritance",
        source="todo.repository.InMemoryTaskRepository",
        target="todo.repository.TaskRepository",
        via="base TaskRepository",
    )
    assert relations(model, "inheritance") == [
        ("InMemoryTaskRepository", "TaskRepository", None, "base TaskRepository")
    ]


def test_bases_are_resolved_to_qualnames(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    repo = model.find_class("InMemoryTaskRepository")
    assert repo is not None
    assert repo.bases == ["todo.repository.TaskRepository"]
    priority = model.find_class("Priority")
    assert priority is not None
    assert priority.bases == ["Enum"]  # external bases stay as written


def test_associations_one_per_attribute_with_multiplicity(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    assert relations(model, "association") == [
        ("Task", "Priority", "1", "attribute priority: Priority"),
        ("InMemoryTaskRepository", "Task", "*", "attribute _tasks: dict[int, Task]"),
        ("TaskService", "TaskRepository", "1", "attribute repo: TaskRepository"),
        ("TaskService", "Task", "*", "attribute history: list[Task]"),
        ("TaskService", "Task", "0..1", "attribute _last: Task | None"),
    ]


def test_dependencies_from_signatures_and_construction(todo_files: dict[str, str]) -> None:
    model = PythonAdapter().code_model(todo_files)

    assert relations(model, "dependency") == [
        ("TaskRepository", "Task", None, "param task: Task"),
    ]


def test_external_types_give_no_relation() -> None:
    files = {
        "src/shop/order.py": (
            "from datetime import datetime\n"
            "from pydantic import BaseModel\n"
            "class Order(BaseModel):\n"
            "    created: datetime\n"
            "    items: list[str]\n"
            "    def at(self, when: datetime) -> datetime: ...\n"
        )
    }

    assert PythonAdapter().code_model(files).relations == []


def test_forward_references_and_future_annotations_resolve() -> None:
    files = {
        "src/shop/__init__.py": "",
        "src/shop/order.py": (
            "from __future__ import annotations\n"
            "from typing import Optional\n"
            "class Order:\n"
            "    customer: 'Customer'\n"
            "    lines: list['OrderLine']\n"
            "    parent: Optional[Order]\n"
            "class OrderLine: ...\n"
            "from shop.customer import Customer\n"
        ),
        "src/shop/customer.py": "class Customer:\n    def __init__(self, name: str) -> None: ...\n",
    }

    found = relations(PythonAdapter().code_model(files), "association")

    assert found == [
        ("Order", "Customer", "1", "attribute customer: 'Customer'"),
        ("Order", "OrderLine", "*", "attribute lines: list['OrderLine']"),
        ("Order", "Order", "0..1", "attribute parent: Optional[Order]"),
    ]


def test_dependency_pairs_are_merged_and_aliases_resolve() -> None:
    files = {
        "src/app/__init__.py": "",
        "src/app/mail.py": "class Mailer: ...\nclass Message: ...\n",
        "src/app/signup.py": (
            "import app.mail as mail\n"
            "from app.mail import Message as Msg\n"
            "class Signup:\n"
            "    def run(self, mailer: mail.Mailer) -> Msg:\n"
            "        note = Msg()\n"
            "        other = Msg()\n"
            "        return note\n"
            "    def again(self, mailer: 'mail.Mailer') -> None: ...\n"
        ),
    }

    found = relations(PythonAdapter().code_model(files), "dependency")

    assert found == [
        ("Signup", "Mailer", None, "param mailer: mail.Mailer"),
        ("Signup", "Message", None, "returns Msg"),
    ]
