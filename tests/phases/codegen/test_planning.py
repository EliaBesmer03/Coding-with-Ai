import pytest

from aise.adapters.python import PythonAdapter
from aise.phases.codegen import Dependency, PlannedFile
from aise.phases.codegen.planning import (
    check_plan,
    code_contract,
    normalize_component_dependencies,
    normalize_design_refs,
    ordered_units,
)
from aise.phases.design.model import Component, DesignClass

from .conftest import REQUIREMENTS, todo_model, todo_plan


def test_clean_todo_plan_has_no_findings() -> None:
    assert check_plan(todo_plan(), todo_model(), REQUIREMENTS) == []


def test_units_are_ordered_provider_before_consumer() -> None:
    plan = todo_plan()
    plan.units.reverse()

    assert [finding.rule for finding in check_plan(plan, todo_model(), REQUIREMENTS)] == [
        "generation-order"
    ]
    assert [unit.component for unit in ordered_units(plan)] == ["Storage", "TodoCli"]


@pytest.mark.parametrize(
    ("path", "rule"),
    [
        ("README.md", "path-outside-package"),
        ("src/other/domain.py", "path-outside-package"),
    ],
)
def test_files_must_stay_inside_the_planned_package(path: str, rule: str) -> None:
    plan = todo_plan()
    plan.units[0].files[1].path = path

    found = check_plan(plan, todo_model(), REQUIREMENTS)

    assert any(item.rule == rule and item.path == path for item in found)


@pytest.mark.parametrize(
    "path",
    [
        "src/todo/tests/test_acceptance.py",
        "src/todo/docs/architecture.md",
        "src/todo/deploy/service.yaml",
        "src/todo/Dockerfile",
        "src/todo/compose.yaml",
        "src/todo/docker-compose.yml",
        "src/todo/README.md",
        "src/todo/pyproject.toml",
    ],
)
def test_plan_rejects_later_phase_and_deterministic_metadata_files(path: str) -> None:
    plan = todo_plan()
    plan.units[1].files[1].path = path
    plan.units[1].files[1].kind = "resource"

    found = check_plan(plan, todo_model(), REQUIREMENTS)

    assert any(item.rule == "phase-owned-file" and item.path == path for item in found)


def test_duplicate_paths_are_reported_once_per_path() -> None:
    plan = todo_plan()
    plan.units[1].files.append(plan.units[0].files[1].model_copy())

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "duplicate-path"
    ]

    assert [(item.path, item.severity) for item in found] == [("src/todo/domain.py", "error")]


def test_duplicate_component_units_are_reported_after_internal_mutation() -> None:
    plan = todo_plan()
    plan.units.append(plan.units[0].model_copy(deep=True))

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "duplicate-component"
    ]

    assert [(item.element, item.severity) for item in found] == [("component:Storage", "error")]


def test_unknown_and_mismatched_references_are_focused() -> None:
    plan = todo_plan()
    file = plan.units[1].files[0]
    file.component = "Storage"
    file.design_elements = ["class:Ghost"]
    file.requirements = ["REQ-99"]
    file.use_cases = ["UC-99"]

    found = check_plan(plan, todo_model(), REQUIREMENTS)

    assert {(item.rule, item.design_ref) for item in found} >= {
        ("file-component", "component:Storage"),
        ("unknown-design-ref", "class:Ghost"),
        ("unknown-requirement", "REQ-99"),
        ("unknown-use-case", "UC-99"),
    }


def test_bare_design_names_are_prefixed_before_the_reference_gate() -> None:
    plan = todo_plan()
    plan.units[0].files[1].design_elements = ["Task"]
    plan.units[0].files[2].design_elements = ["TaskRepository"]
    plan.units[1].files[0].design_elements = ["TaskService"]
    plan.units[1].files[1].design_elements = ["component:TodoCli", "component:Storage"]

    assert any(
        item.rule == "unknown-design-ref" for item in check_plan(plan, todo_model(), REQUIREMENTS)
    )

    normalized = normalize_design_refs(plan, todo_model(), REQUIREMENTS)

    elements = {
        ref for unit in normalized.units for file in unit.files for ref in file.design_elements
    }
    assert {"class:Task", "class:TaskRepository", "class:TaskService"} <= elements
    assert {"component:TodoCli", "component:Storage"} <= elements
    assert check_plan(normalized, todo_model(), REQUIREMENTS) == []


def test_every_internal_class_is_assigned_to_one_python_file() -> None:
    plan = todo_plan()
    plan.units[0].files[1].design_elements = []
    plan.units[1].files[1].design_elements = ["class:TaskRepository"]

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "class-coverage"
    ]

    assert [(item.design_ref, item.message) for item in found] == [
        ("class:Task", "class:Task must be assigned to exactly one planned Python file (found 0)"),
        (
            "class:TaskRepository",
            "class:TaskRepository must be assigned to exactly one planned Python file (found 2)",
        ),
    ]


def test_a_resource_may_serve_a_class_that_a_python_file_implements() -> None:
    """Found in the habit-tracker walkthrough: the template of a controller listed
    class:HabitController, and P4 refused the plan ('cannot be implemented by a resource
    file') although web.py implemented the class. A resource serving a class is fine; only a
    class without a Python implementation is an error."""
    plan = todo_plan()
    unit = plan.units[1]
    owner = next(file for file in unit.files if "class:TaskService" in file.design_elements)
    template = PlannedFile(
        path=owner.path.rsplit("/", 1)[0] + "/templates/index.html",
        component=owner.component,
        purpose="page template",
        kind="resource",
        design_elements=["class:TaskService"],
    )
    unit.files.append(template)

    rules = {item.rule for item in check_plan(plan, todo_model(), REQUIREMENTS)}
    assert "class-resource" not in rules and "class-coverage" not in rules

    owner.design_elements = [e for e in owner.design_elements if e != "class:TaskService"]
    found = [i for i in check_plan(plan, todo_model(), REQUIREMENTS) if i.rule == "class-resource"]
    assert [i.design_ref for i in found] == ["class:TaskService"]  # no Python file left


def test_class_assignment_must_match_approved_component() -> None:
    plan = todo_plan()
    storage_file = plan.units[0].files[1]
    service_file = plan.units[1].files[0]
    storage_file.design_elements, service_file.design_elements = (
        service_file.design_elements,
        storage_file.design_elements,
    )

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "class-component"
    ]

    assert {(item.design_ref, item.element) for item in found} == {
        ("class:Task", "component:TodoCli"),
        ("class:TaskService", "component:Storage"),
    }


def test_component_dependencies_must_match_the_design() -> None:
    plan = todo_plan()
    plan.units[1].depends_on = []

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "component-dependencies"
    ]

    assert len(found) == 1
    assert found[0].element == "component:TodoCli"
    assert "missing Storage" in found[0].message


def test_missing_approved_dependencies_are_restored_but_invented_ones_are_rejected() -> None:
    design = todo_model()
    consumer = next(item for item in design.components if item.name == "TodoCli")
    consumer.depends_on = ["Storage", "ExternalPayments"]
    design.components.append(
        Component(name="ExternalPayments", kind="external", classes=[], depends_on=[])
    )
    plan = todo_plan()
    plan.units[1].depends_on = []

    normalized = normalize_component_dependencies(plan, design)

    assert normalized.units[1].depends_on == ["Storage", "ExternalPayments"]
    assert check_plan(normalized, design, REQUIREMENTS) == []

    normalized.units[1].depends_on.append("Invented")
    found = [
        item
        for item in check_plan(normalized, design, REQUIREMENTS)
        if item.rule == "component-dependencies"
    ]
    assert len(found) == 1
    assert "unexpected Invented" in found[0].message


def test_component_cycle_names_the_complete_cycle() -> None:
    design = todo_model()
    design.components[1].depends_on = ["TodoCli"]

    found = [
        item
        for item in check_plan(todo_plan(), design, REQUIREMENTS)
        if item.rule == "component-cycle"
    ]

    assert len(found) == 1
    assert "Storage -> TodoCli -> Storage" in found[0].message


def test_package_initialisers_and_runtime_module_are_required() -> None:
    plan = todo_plan()
    plan.units[0].files = [
        file for file in plan.units[0].files if not file.path.endswith("__init__.py")
    ]
    plan.units[1].files = [file for file in plan.units[1].files if file.path != "src/todo/cli.py"]

    found = check_plan(plan, todo_model(), REQUIREMENTS)

    assert {item.rule for item in found} >= {"missing-package-init", "invalid-entrypoint"}
    errors = [item for item in found if item.rule == "invalid-entrypoint"]
    assert any(
        "entrypoint=" in item.message and "planned modules=" in item.message for item in errors
    )


def test_dependency_needs_a_known_design_justification() -> None:
    plan = todo_plan()
    plan.dependencies = [Dependency(requirement="fastapi", reason="web", design_refs=[])]

    found = [
        item
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule == "dependency-justification"
    ]

    assert len(found) == 1
    assert "known component or decision" in found[0].message


def test_a_dependency_may_cite_requirements_next_to_its_component() -> None:
    """Found in the habit-tracker walkthrough: the planner prompt asks for requirement,
    decision or component evidence, the planner cited REQ-4 and REQ-7, and the check called
    them unknown design elements, so P4 stopped twice. Known requirement ids are valid."""
    plan = todo_plan()
    plan.dependencies = [
        Dependency(
            requirement="fastapi", reason="web", design_refs=["component:TodoCli", "REQ-1", "REQ-9"]
        )
    ]

    found = [
        item.message
        for item in check_plan(plan, todo_model(), REQUIREMENTS)
        if item.rule in ("unknown-design-ref", "dependency-justification")
    ]

    assert found == ["dependency refers to unknown design element REQ-9"]


def test_external_components_and_classes_are_not_generated_locally() -> None:
    design = todo_model()
    design.classes.append(DesignClass(name="EmailApi", stereotype="external"))
    design.components.append(
        Component(name="Mailer", kind="external", classes=["EmailApi"], technology="HTTP")
    )
    plan = todo_plan()
    plan.units.append(
        plan.units[0].model_copy(
            update={
                "component": "Mailer",
                "files": [
                    PlannedFile(
                        path="src/todo/mailer.py",
                        component="Mailer",
                        purpose="Generated external service",
                        kind="python",
                        design_elements=["class:EmailApi"],
                    )
                ],
            },
            deep=True,
        )
    )

    found = check_plan(plan, design, REQUIREMENTS)

    assert {item.rule for item in found} >= {"external-component-source", "external-class-source"}


def test_code_contract_exposes_only_the_selected_component_public_surface() -> None:
    plan = todo_plan()
    repository_source = "\n".join(
        ["class TaskRepository:", "    pass", "", "def _internal() -> None:", "    pass", ""]
    )
    model = PythonAdapter().code_model(
        {
            "src/todo/domain.py": "class Task:\n    pass\n\ndef helper() -> None:\n    pass\n",
            "src/todo/repository.py": repository_source,
            "src/todo/service.py": "class TaskService:\n    pass\n",
        }
    )

    contract = code_contract(plan.units[0], model)

    assert contract.component == "Storage"
    assert contract.modules == ["todo.domain", "todo.repository"]
    assert contract.classes == ["todo.domain.Task", "todo.repository.TaskRepository"]
    assert contract.public_functions == ["todo.domain.helper"]


def test_units_of_one_dependency_level_can_be_generated_together() -> None:
    from aise.phases.codegen.planning import ordered_units, unit_levels

    plan = todo_plan()
    levels = [[unit.component for unit in level] for level in unit_levels(plan)]

    assert levels == [["Storage"], ["TodoCli"]]  # the CLI depends on the storage
    assert [unit.component for unit in ordered_units(plan)] == ["Storage", "TodoCli"]


def test_aise_orders_the_units_itself_instead_of_refusing_the_plan() -> None:
    """Found in the tic-tac-toe walkthrough: P4 failed three times with 'GameService must be
    generated before GameUI' although generation follows the dependencies anyway."""
    plan = todo_plan()
    plan.units.reverse()

    normalized = normalize_component_dependencies(plan, todo_model())

    assert [unit.component for unit in normalized.units] == ["Storage", "TodoCli"]
    assert check_plan(normalized, todo_model(), REQUIREMENTS) == []


def test_an_external_class_inside_a_local_component_is_generated_as_a_local_wrapper() -> None:
    """Found in the tic-tac-toe walkthrough: the design marked SqliteStore 'external' but put it
    in the app's own service component; it is the app's wrapper around sqlite3, not a
    third-party system, so generating it is right."""
    design = todo_model()
    design.classes.append(DesignClass(name="SqliteStore", stereotype="external"))
    design.components[1].classes.append("SqliteStore")  # Storage, a local component
    plan = todo_plan()
    storage = next(unit for unit in plan.units if unit.component == "Storage")
    storage.files[1].design_elements.append("class:SqliteStore")

    found = check_plan(plan, design, REQUIREMENTS)

    assert "external-class-source" not in {item.rule for item in found}


def test_implicit_runtime_dependencies_are_added_from_the_source() -> None:
    """Found in the end-to-end run: the code used FastAPI forms, the plan lacked
    python-multipart, and every web test failed at setup ('Form data requires
    python-multipart'); the diagnosis called it 'environment', so no phase owned it."""
    from aise.phases.codegen.planning import add_implicit_dependencies

    source = {
        "src/todo/web.py": (
            "from fastapi import FastAPI, Form\n"
            "from fastapi.templating import Jinja2Templates\n"
            "app = FastAPI()\n"
            "templates = Jinja2Templates(directory='t')\n"
            "@app.post('/x')\n"
            "def x(title: str = Form(...)) -> str:\n"
            "    return title\n"
        )
    }
    plan = todo_plan()

    added = add_implicit_dependencies(plan, source)
    again = add_implicit_dependencies(added, source)

    names = [item.requirement.split(">", 1)[0] for item in added.dependencies]
    assert "python-multipart" in names and "jinja2" in names
    assert again.dependencies == added.dependencies  # idempotent
    assert add_implicit_dependencies(plan, {"src/todo/cli.py": "print(1)\n"}) == plan
