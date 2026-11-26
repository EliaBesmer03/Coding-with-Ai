from collections.abc import Mapping

import pytest

from aise.adapters.python import PythonAdapter
from aise.core.prompts import PACKAGE_PROMPTS
from aise.phases.codegen import CodeFinding, CodePlan, PlannedFile, check_code
from aise.phases.design.model import (
    Attribute,
    Component,
    Decision,
    DesignClass,
    DesignModel,
    Node,
    Operation,
    Parameter,
    Relation,
    Step,
)

from .conftest import REQUIREMENTS, clean_files, todo_model, todo_plan


def findings(
    files: Mapping[str, str] | None = None,
    *,
    design_classes: list[DesignClass] | None = None,
    design: DesignModel | None = None,
    plan: CodePlan | None = None,
) -> list[CodeFinding]:
    sources = dict(files or clean_files())
    approved_design = design or todo_model()
    if design_classes:
        approved_design.classes.extend(design_classes)
    model = PythonAdapter().code_model(sources)
    return check_code(plan or todo_plan(), approved_design, REQUIREMENTS, sources, model)


def rules(found: list[CodeFinding]) -> set[str]:
    return {item.rule for item in found}


def test_quality_clean_shared_fixture_has_no_findings() -> None:
    assert findings() == []


def test_alignment_preserves_dunder_operation_names() -> None:
    design = todo_model()
    task = next(item for item in design.classes if item.name == "Task")
    task.operations.append(
        Operation(
            name="__init__",
            parameters=[
                Parameter(name="id", type="int"),
                Parameter(name="title", type="str"),
                Parameter(name="done", type="bool"),
            ],
        )
    )
    sources = clean_files()
    sources["src/todo/domain.py"] = sources["src/todo/domain.py"].replace(
        "    # @trace -> UC-2, REQ-2\n",
        "    def __init__(self, id: int, title: str, done: bool) -> None:\n"
        "        self.id = id\n"
        "        self.title = title\n"
        "        self.__done = done\n\n"
        "    # @trace -> UC-2, REQ-2\n",
    )

    found = findings(sources, design=design)

    assert not any(
        item.rule == "operation-missing" and item.element == "Task.__init__" for item in found
    )


def test_alignment_ignores_leading_underscores_of_private_design_names() -> None:
    """A design may name a private operation `_snapshot`; the code writes `__snapshot`.

    Privacy is expressed by visibility, so both names denote the same operation (found in the
    P1-P7 walkthrough: P4 could never satisfy such a design).
    """
    design = todo_model()
    repository = next(item for item in design.classes if item.name == "TaskRepository")
    repository.operations.append(Operation(name="_snapshot", returns="int", visibility="private"))
    add_task = next(item for item in design.sequences if item.name == "add-task")
    add_task.steps.insert(
        2, Step(source="TaskRepository", target="TaskRepository", message="_snapshot()")
    )
    sources = clean_files()
    sources["src/todo/repository.py"] = sources["src/todo/repository.py"].replace(
        "        self._tasks[task.id] = task\n",
        "        self._tasks[task.id] = task\n        self.__snapshot()\n\n"
        "    def __snapshot(self) -> int:\n        return len(self._tasks)\n",
    )

    found = findings(sources, design=design)

    assert not {
        (item.rule, item.element)
        for item in found
        if item.rule in {"operation-missing", "sequence-call", "operation-visibility"}
    }


def test_inventory_reports_parse_missing_and_unplanned_source_stably() -> None:
    files = clean_files()
    files.pop("src/todo/domain.py")
    files["src/todo/repository.py"] = "def broken(:\n"
    files["src/todo/extra.py"] = "VALUE: int = 1\n"

    found = findings(files)

    assert {"parse-error", "missing-planned-file", "unplanned-source"} <= rules(found)
    assert any(item.path == "src/todo/domain.py" for item in found)
    assert any(item.path == "src/todo/extra.py" for item in found)
    keys = [(item.path or "", item.rule, item.element or "") for item in found]
    assert keys == sorted(keys)
    assert len(found) == len({item.model_dump_json() for item in found})


@pytest.mark.parametrize(
    "body",
    [
        "pass",
        "...",
        "raise NotImplementedError",
        "return NotImplementedError()",
        '"""Not implemented yet."""',
        "# TODO: implement this\n    return 0",
        "# FIXME: implement this\n    return 0",
    ],
)
def test_quality_rejects_concrete_placeholders(body: str) -> None:
    files = clean_files()
    files["src/todo/cli.py"] = f"def main() -> int:\n    {body}\n"

    found = findings(files)

    assert "placeholder" in rules(found)
    assert any(item.path == "src/todo/cli.py" and item.element == "main" for item in found)


def test_quality_allows_placeholder_bodies_for_an_approved_interface() -> None:
    files = clean_files()
    files["src/todo/repository.py"] += """\

class Clock:
    def now(self) -> str: ...
"""
    interface = DesignClass(
        name="Clock",
        stereotype="interface",
        operations=[Operation(name="now", returns="str")],
    )

    found = findings(files, design_classes=[interface])

    assert not any(item.rule == "placeholder" and item.element == "Clock.now" for item in found)


def test_quality_requires_annotations_on_every_public_parameter_and_return() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = "def main(value):\n    return 0\n"

    found = [item for item in findings(files) if item.rule == "missing-annotation"]

    assert len(found) == 1
    assert found[0].element == "main"
    assert "value" in found[0].message
    assert "return" in found[0].message


def test_quality_rejects_wildcard_imports() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
from todo.domain import *


def main() -> int:
    return 0
"""

    found = findings(files)

    assert any(item.rule == "wildcard-import" and item.path == "src/todo/cli.py" for item in found)


def test_quality_rejects_duplicate_definitions_of_a_design_class() -> None:
    files = clean_files()
    files["src/todo/service.py"] += """\

class Task:
    value: int = 1
"""

    found = findings(files)

    assert any(item.rule == "duplicate-design-class" and item.element == "Task" for item in found)


@pytest.mark.parametrize(
    ("statement", "expected_rule"),
    [
        ('eval("1 + 1")', "unsafe-dynamic-execution"),
        ('exec("value = 1")', "unsafe-dynamic-execution"),
        ('compile("value = 1", "<generated>", "exec")', "unsafe-dynamic-execution"),
        (
            'from builtins import eval as evaluate\n    evaluate("1 + 1")',
            "unsafe-dynamic-execution",
        ),
        ('__import__("plugins")', "unsafe-dynamic-import"),
        ('importlib.import_module("plugins")', "unsafe-dynamic-import"),
        (
            'from importlib import import_module as load\n    load("plugins")',
            "unsafe-dynamic-import",
        ),
        (
            'importlib.util.spec_from_file_location("plugin", "/tmp/plugin.py")',
            "unsafe-dynamic-import",
        ),
        ('subprocess.run(["echo", "ok"], shell=True)', "unsafe-shell"),
        ('subprocess.run(["echo", "ok"], shell=1)', "unsafe-shell"),
    ],
)
def test_safety_rejects_dynamic_execution_loading_and_shells(
    statement: str, expected_rule: str
) -> None:
    files = clean_files()
    files["src/todo/cli.py"] = f"""\
import importlib
import subprocess


def main() -> int:
    {statement}
    return 0
"""

    found = findings(files)

    assert expected_rule in rules(found)


def test_safety_rejects_embedded_secret_literals() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
API_TOKEN = "sk-live-embedded-value"


def main() -> int:
    return 0
"""

    found = findings(files)

    assert any(item.rule == "embedded-secret" and item.element == "API_TOKEN" for item in found)


def test_safety_accepts_reading_a_named_secret_from_the_environment() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = """\
import os

API_TOKEN = os.environ["API_TOKEN"]


def main() -> int:
    return 0
"""

    found = findings(files)

    assert not any(item.rule == "embedded-secret" for item in found)


def test_alignment_clean_shared_fixture_matches_the_design() -> None:
    assert not any(
        item.rule.startswith(("class-", "attribute-", "operation-", "stereotype-", "relation-"))
        for item in findings()
    )


def test_alignment_reports_missing_classes_attributes_and_operations() -> None:
    files = clean_files()
    files["src/todo/domain.py"] = files["src/todo/domain.py"].replace(
        "    title: str\n", "    title: int\n"
    )
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "    def add(self, title: str) -> Task:\n", "    def create(self, title: str) -> Task:\n"
    )
    files["src/todo/repository.py"] = files["src/todo/repository.py"].replace(
        "class TaskRepository:", "class Repository:"
    )

    found = findings(files)

    assert "class-missing" in rules(found)
    assert any(item.rule == "attribute-type" and item.element == "Task.title" for item in found)
    assert any(
        item.rule == "operation-missing" and item.element == "TaskService.add" for item in found
    )


def test_alignment_normalises_qualified_optional_and_collection_types() -> None:
    design = todo_model()
    task = next(item for item in design.classes if item.name == "Task")
    task.attributes[1].type = "typing.Optional[builtins.str]"
    repository = next(item for item in design.classes if item.name == "TaskRepository")
    repository.attributes.append(
        Attribute(name="tasks", type="typing.List[todo.domain.Task]", visibility="protected")
    )
    files = clean_files()
    files["src/todo/domain.py"] = files["src/todo/domain.py"].replace(
        "    title: str\n", "    title: str | None\n"
    )
    files["src/todo/repository.py"] = files["src/todo/repository.py"].replace(
        "self._tasks: dict[int, Task] = {}", "self._tasks: list[Task] = []"
    )

    found = findings(files, design=design)

    assert not any(item.rule == "attribute-type" and item.element == "Task.title" for item in found)
    assert not any(
        item.rule == "attribute-type" and item.element == "TaskRepository.tasks" for item in found
    )


def test_alignment_rejects_incompatible_visibility_parameters_and_return_types() -> None:
    files = clean_files()
    files["src/todo/domain.py"] = files["src/todo/domain.py"].replace(
        "    __done: bool = False", "    done: bool = False"
    )
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "def add(self, title: str) -> Task:", "def add(self, name: int) -> str:"
    )

    found = findings(files)

    assert any(
        item.rule == "attribute-visibility" and item.element == "Task.done" for item in found
    )
    assert any(
        item.rule == "operation-signature" and item.element == "TaskService.add" for item in found
    )


def test_operation_signature_message_names_expected_and_found_signature() -> None:
    # An operation without an approved return type must be annotated ``-> None``. The repair
    # agent only sees the finding message, so it has to state both signatures exactly.
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "def complete(self, task_id: int) -> None:", "def complete(self, task_id: int) -> int:"
    )

    found = findings(files)

    [signature] = [
        item
        for item in found
        if item.rule == "operation-signature" and item.element == "TaskService.complete"
    ]
    assert signature.message == (
        "expected complete(task_id: int) -> None, found complete(task_id: int) -> int"
    )


def test_operation_signature_message_reports_a_removed_return_annotation() -> None:
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "def complete(self, task_id: int) -> None:", "def complete(self, task_id: int):"
    )

    found = findings(files)

    [signature] = [
        item
        for item in found
        if item.rule == "operation-signature" and item.element == "TaskService.complete"
    ]
    assert signature.message == (
        "expected complete(task_id: int) -> None, found complete(task_id: int) -> <missing>"
    )


def test_codegen_prompts_require_none_for_operations_without_return_type() -> None:
    for name in ("write.md", "edit.md"):
        text = (PACKAGE_PROMPTS / "codegen" / name).read_text()
        assert "without an approved return type is annotated `-> None`" in " ".join(text.split())


def test_alignment_rejects_duplicate_approved_operations() -> None:
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "    def complete(self, task_id: int) -> None:\n",
        "    def add(self, title: str) -> Task:\n"
        "        return Task(id=2, title=title)\n\n"
        "    def complete(self, task_id: int) -> None:\n",
    )

    found = findings(files)

    assert any(
        item.rule == "operation-duplicate" and item.element == "TaskService.add" for item in found
    )


def test_alignment_rejects_duplicate_approved_attribute_declarations() -> None:
    files = clean_files()
    files["src/todo/domain.py"] = files["src/todo/domain.py"].replace(
        "    title: str\n", "    title: str\n    title: str\n"
    )

    found = findings(files)

    assert any(
        item.rule == "attribute-duplicate" and item.element == "Task.title" for item in found
    )


def test_alignment_enforces_enum_interface_and_concrete_stereotypes() -> None:
    design = todo_model()
    next(item for item in design.classes if item.name == "Task").stereotype = "enum"
    next(item for item in design.classes if item.name == "TaskRepository").stereotype = "interface"

    found = findings(design=design)

    assert {item.element for item in found if item.rule == "stereotype-mismatch"} == {
        "Task",
        "TaskRepository",
    }


def test_relation_requires_approved_associations_and_dependencies() -> None:
    files = clean_files()
    files["src/todo/repository.py"] = files["src/todo/repository.py"].replace(
        "self._tasks: dict[int, Task] = {}", "self._tasks = {}"
    )
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "repository: TaskRepository", "repository: object"
    )
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "from todo.repository import TaskRepository\n", ""
    )

    found = findings(files)

    missing = {item.design_ref for item in found if item.rule == "relation-missing"}
    assert "TaskRepository->Task" in missing
    assert "TaskService->TaskRepository" in missing


def test_relation_accepts_approved_inheritance_and_reports_when_missing() -> None:
    design = todo_model()
    design.relations.append(
        Relation(kind="inheritance", source="TaskService", target="TaskRepository")
    )

    missing = findings(design=design)
    inherited_files = clean_files()
    inherited_files["src/todo/service.py"] = inherited_files["src/todo/service.py"].replace(
        "class TaskService:", "class TaskService(TaskRepository):"
    )
    present = findings(inherited_files, design=design)

    assert any(
        item.rule == "relation-missing" and item.design_ref == "TaskService->TaskRepository"
        for item in missing
    )
    assert not any(
        item.rule == "relation-missing" and item.design_ref == "TaskService->TaskRepository"
        for item in present
    )


def test_relation_accepts_an_explicit_import_as_dependency_evidence() -> None:
    design = todo_model()
    design.relations.append(Relation(kind="dependency", source="Task", target="TaskService"))
    files = clean_files()
    files["src/todo/domain.py"] = (
        "from todo.service import TaskService\n" + files["src/todo/domain.py"]
    )

    found = findings(files, design=design)

    assert not any(
        item.rule == "relation-missing" and item.design_ref == "Task->TaskService" for item in found
    )


def test_component_reports_wrong_class_ownership_and_provider_to_consumer_imports() -> None:
    plan = todo_plan()
    service_file = next(
        file for unit in plan.units for file in unit.files if file.path == "src/todo/service.py"
    )
    service_file.component = "Storage"
    files = clean_files()
    files["src/todo/domain.py"] = "from todo.cli import main\n" + files["src/todo/domain.py"]

    found = findings(files, plan=plan)

    assert any(item.rule == "class-component" and item.element == "TaskService" for item in found)
    assert any(
        item.rule == "component-import" and item.design_ref == "Storage->TodoCli" for item in found
    )


def test_the_entrypoint_module_may_wire_components_it_reaches_transitively() -> None:
    """Found in the expenses walkthrough: web.py (WebInterface, the gunicorn entrypoint) had to
    create ExpenseRepository (ExpenseStorage) for ExpenseService (ExpenseCore). WebInterface
    reaches ExpenseStorage only through ExpenseCore, so P4 refused the import and no repair
    could satisfy both the wiring decision and the rule. The composition root may wire what its
    component reaches transitively; every other module keeps the direct-dependency rule."""
    design = todo_model()
    storage = next(item for item in design.components if item.name == "Storage")
    storage.classes = ["TaskRepository"]
    storage.depends_on = ["Domain"]
    design.components.append(Component(name="Domain", kind="library", classes=["Task"]))
    plan = todo_plan()
    domain_file = next(
        file for unit in plan.units for file in unit.files if file.path == "src/todo/domain.py"
    )
    domain_file.component = "Domain"
    files = clean_files()
    files["src/todo/cli.py"] = "from todo.domain import Task\n" + files["src/todo/cli.py"]

    found = [
        item
        for item in findings(files, design=design, plan=plan)
        if item.rule == "component-import"
    ]

    assert [(item.path, item.design_ref) for item in found] == [
        ("src/todo/service.py", "TodoCli->Domain")
    ]


def test_component_external_dependency_requires_a_local_interface_boundary() -> None:
    design = todo_model()
    design.components.append(Component(name="Payments", kind="external"))
    todo_component = next(item for item in design.components if item.name == "TodoCli")
    todo_component.depends_on.append("Payments")

    found = findings(design=design)

    assert any(
        item.rule == "external-boundary" and item.design_ref == "component:Payments"
        for item in found
    )

    payments = next(item for item in design.components if item.name == "Payments")
    payments.classes.append("PaymentGateway")
    design.classes.extend(
        [
            DesignClass(name="PaymentGateway", stereotype="external"),
            DesignClass(
                name="PaymentPort",
                stereotype="interface",
                operations=[Operation(name="charge", parameters=[], returns="bool")],
            ),
        ]
    )
    todo_component.classes.append("PaymentPort")
    design.relations.append(
        Relation(kind="dependency", source="PaymentPort", target="PaymentGateway")
    )
    files = clean_files()
    files["src/todo/service.py"] += """\

from typing import Protocol


class PaymentPort(Protocol):
    def charge(self) -> bool: ...
"""

    with_boundary = findings(files, design=design)

    assert not any(item.rule == "external-boundary" for item in with_boundary)


def test_call_clean_shared_fixture_matches_every_class_to_class_sequence_step() -> None:
    assert not any(
        item.rule.startswith(("sequence-", "async-", "dynamic-call")) for item in findings()
    )


def test_call_missing_names_sequence_source_target_and_operation() -> None:
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "        self._repository.save(task)\n", "        return task\n"
    )

    found = findings(files)

    [missing] = [
        item
        for item in found
        if item.rule == "sequence-call" and item.design_ref == "sequence:add-task"
    ]
    assert missing.element == "TaskService->TaskRepository.save"
    assert all(
        name in missing.message for name in ("add-task", "TaskService", "TaskRepository", "save")
    )


def test_call_through_an_indirectly_reached_class_is_a_dynamic_call_not_missing() -> None:
    """Found in the expenses walkthrough: `expense.category.display_name()` in the controller
    and `total.add(...)` on a tuple-unpacked Money in the service have no resolvable receiver
    type. The fallback only accepted them with a direct code relation, but the controller
    reaches Category (and the service Money) through Expense, so P4 reported calls that were
    there as missing."""
    files = clean_files()
    files["src/todo/service.py"] = """\
from todo.repository import TaskRepository


# @trace -> class:TaskService
class TaskService:
    def __init__(self, repository: TaskRepository) -> None:
        self._repository = repository

    # @trace -> UC-1, REQ-1
    def add(self, title: str) -> None:
        self._repository.save(title)

    # @trace -> UC-2, REQ-2
    def complete(self, task_id: int) -> None:
        pending = {task_id: self._repository.get(task_id)}
        for _, task in pending.items():
            task.complete()
"""

    found = findings(files)

    assert not any(
        item.rule == "sequence-call" and item.element == "TaskService->Task.complete"
        for item in found
    )
    assert any(
        item.rule == "dynamic-call"
        and item.severity == "warning"
        and item.element == "TaskService->Task.complete"
        for item in found
    )


def test_call_async_step_requires_an_async_target_operation() -> None:
    design = todo_model()
    save_step = next(
        step
        for sequence in design.sequences
        for step in sequence.steps
        if step.source == "TaskService"
        and step.target == "TaskRepository"
        and "save" in step.message
    )
    save_step.kind = "async"

    found = findings(design=design)

    assert any(
        item.rule == "async-target" and item.element == "TaskRepository.save" for item in found
    )


def test_call_actor_external_note_and_return_steps_are_not_required_as_local_calls() -> None:
    design = todo_model()
    design.sequences[0].steps.extend(
        [
            type(design.sequences[0].steps[0])(
                source="User", target="TaskService", message="open()", kind="note"
            ),
            type(design.sequences[0].steps[0])(
                source="TaskService", target="User", message="done", kind="return"
            ),
        ]
    )

    found = findings(design=design)

    assert not any(item.rule == "sequence-call" and "User" in item.message for item in found)


def test_call_actor_steps_are_not_local_calls_when_an_actor_shares_a_class_name() -> None:
    design = todo_model()
    design.classes.append(DesignClass(name="User", stereotype="entity"))
    design.sequences[0].steps.append(
        type(design.sequences[0].steps[0])(
            source="TaskService",
            target="User",
            message="notify()",
        )
    )

    found = findings(design=design)

    assert not any(
        item.rule == "sequence-call"
        and item.element
        in {
            "User->TaskService.add",
            "User->TaskService.complete",
            "TaskService->User.notify",
        }
        for item in found
    )


def test_call_matches_a_protected_method_by_its_visible_design_name() -> None:
    design = todo_model()
    task_service = next(item for item in design.classes if item.name == "TaskService")
    task_service.operations.append(Operation(name="authorize"))
    design.sequences[0].steps.insert(
        1,
        type(design.sequences[0].steps[0])(
            source="TaskService",
            target="TaskService",
            message="authorize()",
        ),
    )
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "    # @trace -> UC-1, REQ-1\n"
        "    def add(self, title: str) -> Task:\n"
        "        task = Task(id=1, title=title)\n",
        "    def _authorize(self) -> None:\n"
        "        return None\n\n"
        "    # @trace -> UC-1, REQ-1\n"
        "    def add(self, title: str) -> Task:\n"
        "        self._authorize()\n"
        "        task = Task(id=1, title=title)\n",
    )

    found = findings(files, design=design)

    assert not any(
        item.rule == "sequence-call" and item.element == "TaskService->TaskService.authorize"
        for item in found
    )


def test_call_unresolved_dynamic_dispatch_with_relation_evidence_is_a_warning() -> None:
    files = clean_files()
    files["src/todo/service.py"] = (
        files["src/todo/service.py"]
        .replace(
            "        self._repository.save(task)\n",
            "        cast(Any, self._repository).save(task)\n",
        )
        .replace(
            "from todo.domain import Task\n",
            "from typing import Any, cast\n\nfrom todo.domain import Task\n",
        )
    )

    found = findings(files)

    [warning] = [item for item in found if item.rule == "dynamic-call"]
    assert warning.severity == "warning"
    assert warning.element == "TaskService->TaskRepository.save"


def test_trace_clean_shared_fixture_has_complete_traceability() -> None:
    assert not any(item.rule.startswith("trace-") for item in findings())


def test_trace_requires_an_adjacent_design_class_tag_on_every_generated_class() -> None:
    files = clean_files()
    files["src/todo/domain.py"] = files["src/todo/domain.py"].replace(
        "# @trace -> class:Task\n", ""
    )

    found = findings(files)

    assert any(item.rule == "trace-class" and item.element == "Task" for item in found)


def test_trace_interaction_methods_require_use_case_and_functional_requirement_ids() -> None:
    files = clean_files()
    files["src/todo/service.py"] = files["src/todo/service.py"].replace(
        "    # @trace -> UC-1, REQ-1\n    def add",
        "    # @trace -> REQ-2\n    def add",
    )

    found = findings(files)

    [missing] = [
        item
        for item in found
        if item.rule == "trace-interaction" and item.element == "TaskService.add"
    ]
    assert "UC-1" in missing.message and "REQ-1" in missing.message


def test_trace_every_functional_requirement_use_case_and_design_class_reaches_code() -> None:
    files = clean_files()
    for path in ("src/todo/service.py", "src/todo/repository.py"):
        files[path] = files[path].replace("UC-1, REQ-1", "REQ-2")

    found = findings(files)

    assert any(item.rule == "trace-coverage" and item.element == "UC-1" for item in found)
    assert not any(item.rule == "trace-coverage" and item.element == "REQ-1" for item in found)


def test_trace_reports_malformed_and_dangling_code_tags() -> None:
    files = clean_files()
    files["src/todo/cli.py"] = (
        "# @trace REQ-1\n# @trace -> REQ-99, class:Ghost\n" + files["src/todo/cli.py"]
    )

    found = findings(files)

    assert any(item.rule == "trace-tag" and item.path == "src/todo/cli.py" for item in found)
    dangling = [item for item in found if item.rule == "trace-dangling"]
    assert {item.element for item in dangling} == {"REQ-99", "class:Ghost"}


def test_trace_resource_file_level_tags_use_the_real_validation_rules() -> None:
    plan = todo_plan()
    plan.units[0].files.append(
        PlannedFile(
            path="src/todo/schema.json",
            component="Storage",
            purpose="Storage schema",
            kind="resource",
            requirements=["REQ-1"],
        )
    )
    files = clean_files()
    files["src/todo/schema.json"] = '// @trace -> REQ-1\n{"type": "object"}\n'

    valid = findings(files, plan=plan)
    files["src/todo/schema.json"] = '// @trace -> REQ-404\n{"type": "object"}\n'
    invalid = findings(files, plan=plan)

    assert not any(
        item.rule.startswith("trace-") and item.path == "src/todo/schema.json" for item in valid
    )
    assert any(
        item.rule == "trace-dangling"
        and item.path == "src/todo/schema.json"
        and item.element == "REQ-404"
        for item in invalid
    )


def test_trace_in_memory_index_accepts_decisions_and_deployment_nodes() -> None:
    plan = todo_plan()
    plan.units[0].files.append(
        PlannedFile(
            path="src/todo/schema.json",
            component="Storage",
            purpose="Storage schema",
            kind="resource",
            requirements=["REQ-1"],
        )
    )
    files = clean_files()
    files["src/todo/schema.json"] = '// @trace -> D-1, node:Laptop, REQ-1\n{"type": "object"}\n'
    design = todo_model().model_copy(
        update={
            "decisions": [
                Decision(
                    id="D-1",
                    title="JSON storage",
                    decision="Use a local JSON file.",
                    requirements=["REQ-1"],
                )
            ],
            "nodes": [Node(name="Laptop", kind="host")],
        }
    )

    found = findings(files, plan=plan, design=design)

    assert not any(
        item.rule == "trace-dangling" and item.path == "src/todo/schema.json" for item in found
    )


def test_missing_interaction_trace_ids_are_added_deterministically() -> None:
    """Found in the habit-tracker walkthrough: P4 stopped after nine minutes because one
    method lacked six trace ids, which neither the writer nor its repair added. aise knows
    exactly which ids belong to which method, so it adds them itself."""
    from aise.phases.codegen.trace_checks import complete_interaction_traces

    files = clean_files()
    files["src/todo/service.py"] = (
        files["src/todo/service.py"]
        .replace("    # @trace -> UC-1, REQ-1\n    def add", "    def add")
        .replace(
            "    # @trace -> UC-2, REQ-2\n    def complete",
            "    # @trace -> REQ-2\n    def complete",
        )
    )
    assert any(item.rule == "trace-interaction" for item in findings(files))

    completed = complete_interaction_traces(
        todo_plan(), todo_model(), REQUIREMENTS, files, PythonAdapter().code_model(files)
    )

    assert not any(item.rule == "trace-interaction" for item in findings(completed))
    assert "    # @trace -> REQ-1, UC-1\n    def add" in completed["src/todo/service.py"]
    assert completed["src/todo/domain.py"] == files["src/todo/domain.py"]  # untouched


def test_an_ignored_exception_is_not_a_placeholder() -> None:
    """Found in the habit-tracker walkthrough: `except sqlite3.Error: pass` while closing a
    connection stopped P4 as an 'incomplete implementation marker'. A bare `pass` as the
    whole handler deliberately ignores that error; a `pass` body elsewhere still counts."""
    files = clean_files()
    files["src/todo/repository.py"] = files["src/todo/repository.py"].replace(
        "        return self._tasks[task_id]\n",
        "        try:\n            return self._tasks[task_id]\n"
        "        except KeyError:\n            pass\n"
        "        raise LookupError(task_id)\n",
    )

    assert "placeholder" not in rules(findings(files))

    files["src/todo/repository.py"] = files["src/todo/repository.py"].replace(
        "        raise LookupError(task_id)\n", "        if task_id:\n            pass\n"
    )
    assert "placeholder" in rules(findings(files))


def test_a_constructor_step_is_satisfied_by_constructing_the_class() -> None:
    """Found in the habit-tracker walkthrough: the design named HabitSummary's constructor as
    an operation 'HabitSummary'; when the code called HabitSummary(...) the check demanded the
    odd HabitSummary.HabitSummary(...), so a code fix for two real bugs was refused."""
    from aise.phases.design.model import Operation, Step

    design = todo_model()
    task = next(item for item in design.classes if item.name == "Task")
    task.operations.append(Operation(name="Task"))
    design.sequences[0].steps.insert(
        1, Step(source="TaskService", target="Task", message="Task(title)")
    )

    found = [item for item in findings(design=design) if item.rule == "sequence-call"]

    assert found == []  # TaskService.add builds Task(id=1, title=title)
