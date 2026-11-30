from collections.abc import Callable

import pytest

from aise.phases.design import check, render
from aise.phases.design.checks import Finding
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
    Step,
    UseCase,
)

from .conftest import REQUIREMENTS, todo_model


def findings(model: DesignModel, rule: str) -> list[Finding]:
    return [f for f in check(model, REQUIREMENTS) if f.rule == rule]


def test_a_clean_model_has_no_findings() -> None:
    model = todo_model()
    assert check(model, REQUIREMENTS, render(model)) == []


def test_uncovered_functional_requirement() -> None:
    model = todo_model()
    model.use_cases[1].requirements = []
    found = findings(model, "uncovered-requirement")
    assert [(f.element, f.severity, f.stage) for f in found] == [("REQ-2", "error", "usecases")]


def test_non_functional_requirements_need_no_use_case() -> None:
    assert findings(todo_model(), "uncovered-requirement") == []  # NFR-1 is not listed


def broken(change: Callable[[DesignModel], None]) -> DesignModel:
    model = todo_model()
    change(model)
    return model


@pytest.mark.parametrize(
    ("change", "element", "stage"),
    [
        (lambda m: m.use_cases[0].actors.append("Admin"), "UC-1", "usecases"),
        (lambda m: m.use_cases[0].requirements.append("REQ-9"), "UC-1", "usecases"),
        (lambda m: m.classes[0].requirements.append("REQ-9"), "class:Task", "domain"),
        (
            lambda m: m.relations.append(Relation(kind="association", source="Task", target="Tag")),
            "class:Task",
            "domain",
        ),
        (lambda m: setattr(m.sequences[0], "use_case", "UC-9"), "sequence:add-task", "behaviour"),
        (lambda m: m.sequences[0].participants.append("Ghost"), "sequence:add-task", "behaviour"),
        (
            lambda m: m.sequences[0].steps.append(Step(source="User", target="Ghost", message="x")),
            "sequence:add-task",
            "behaviour",
        ),
        (lambda m: m.components[0].classes.append("Ghost"), "component:TodoCli", "architecture"),
        (lambda m: m.components[1].depends_on.append("Cache"), "component:Storage", "architecture"),
        (lambda m: m.nodes[0].hosts.append("Cache"), "node:Laptop", "architecture"),
        (
            lambda m: m.nodes[0].connects_to.append(Link(node="Cloud")),
            "node:Laptop",
            "architecture",
        ),
        (lambda m: m.decisions[0].elements.append("class:Ghost"), "D-1", "domain"),
        (lambda m: m.decisions[0].elements.append("UC-9"), "D-1", "usecases"),
        (lambda m: m.decisions[0].requirements.append("REQ-9"), "D-1", "usecases"),
    ],
)
def test_unknown_references(
    change: Callable[[DesignModel], None], element: str, stage: str
) -> None:
    found = findings(broken(change), "unknown-reference")
    assert [(f.element, f.severity, f.stage) for f in found] == [(element, "error", stage)]


def test_sequence_participants_may_be_actors_classes_or_components() -> None:
    model = todo_model()
    model.sequences[0].participants.append("Storage")
    assert findings(model, "unknown-reference") == []


def test_unknown_operation() -> None:
    model = todo_model()
    model.sequences[1].steps.append(
        Step(source="TaskService", target="Task", message="archive(reason)")
    )
    found = findings(model, "unknown-operation")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("sequence:complete-task", "error", "behaviour")
    ]
    assert "Task.archive" in found[0].message


def test_returns_notes_constructors_and_inherited_operations_are_not_unknown() -> None:
    model = todo_model()
    model.classes.append(DesignClass(name="UrgentTask", stereotype="entity"))
    model.relations.append(Relation(kind="inheritance", source="UrgentTask", target="Task"))
    model.sequences[1].steps += [
        Step(source="Task", target="TaskService", message="done", kind="return"),
        Step(source="Task", target="Task", message="thinks", kind="note"),
        Step(source="TaskService", target="Task", message="Task(title)"),
        Step(source="TaskService", target="UrgentTask", message="complete()"),
        Step(source="TaskService", target="User", message="show it"),  # actor, not a class
    ]
    assert findings(model, "unknown-operation") == []


def test_class_without_requirement() -> None:
    model = todo_model()
    model.classes.append(DesignClass(name="AuditLog", stereotype="service"))
    model.classes.append(DesignClass(name="Colour", stereotype="value"))  # values are fine
    model.components[1].classes += ["AuditLog", "Colour"]
    found = findings(model, "class-without-requirement")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("class:AuditLog", "warning", "domain")
    ]


def test_a_class_used_in_a_sequence_is_explained_by_its_use_case() -> None:
    model = todo_model()
    model.classes[0].requirements = []
    assert findings(model, "class-without-requirement") == []  # Task is in complete-task


def test_duplicate_names() -> None:
    model = todo_model()
    model.classes.append(DesignClass(name="Task", stereotype="value"))
    model.components.append(Component(name="Storage", kind="service"))
    model.nodes.append(Node(name="Laptop", kind="device"))
    found = findings(model, "duplicate-name")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("class:Task", "error", "domain"),
        ("component:Storage", "error", "architecture"),
        ("node:Laptop", "error", "architecture"),
    ]


def test_invalid_identifiers() -> None:
    model = todo_model()
    model.classes.append(
        DesignClass(
            name="Due Date",
            stereotype="value",
            attributes=[Attribute(name="day-of-week", type="int")],
            operations=[Operation(name="class", parameters=[Parameter(name="2nd", type="int")])],
        )
    )
    model.components[1].classes.append("Due Date")
    found = findings(model, "invalid-identifier")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("class:Due Date", "error", "domain")
    ] * 4
    assert ["'Due Date'" in found[0].message, "'day-of-week'" in found[1].message] == [True, True]


def test_use_case_without_sequence() -> None:
    model = todo_model()
    model.use_cases.append(UseCase(id="UC-3", name="List", actors=["User"], requirements=["REQ-1"]))
    found = findings(model, "use-case-without-sequence")
    assert [(f.element, f.severity, f.stage) for f in found] == [("UC-3", "warning", "behaviour")]


def test_unassigned_class_only_when_components_exist() -> None:
    model = todo_model()
    model.components[1].classes = ["Task"]
    found = findings(model, "unassigned-class")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("class:TaskRepository", "warning", "architecture")
    ]
    model.components = []
    model.nodes = []
    assert findings(model, "unassigned-class") == []


def test_hand_edited_view() -> None:
    model = todo_model()
    files = render(model)
    files["design/class.mmd"] += "  class Extra\n"
    files["design/sequence-old.mmd"] = "sequenceDiagram\n"
    found = [f for f in check(model, REQUIREMENTS, files) if f.rule == "hand-edited-view"]
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("design/class.mmd", "warning", None),
        ("design/sequence-old.mmd", "warning", None),
    ]


def test_hand_edits_are_only_checked_when_files_are_given() -> None:
    assert findings(todo_model(), "hand-edited-view") == []


def test_decision_elements_may_name_any_model_element() -> None:
    model = todo_model()
    model.decisions.append(
        Decision(
            id="D-2",
            title="t",
            decision="d",
            elements=[
                "UC-1", "class:Task", "component:Storage", "node:Laptop",
                "sequence:add-task", "actor:User",
            ],
        )
    )  # fmt: skip
    assert check(model, REQUIREMENTS) == []


def test_decision_elements_may_name_requirements() -> None:
    """Found in the expenses walkthrough: a decision listed REQ-6 among its elements; the
    check read it as a use case and said 'REQ-6 does not exist', so the design agent removed
    the decision's (correct) requirements instead. A requirement id is a valid element."""
    model = todo_model()
    model.decisions.append(
        Decision(id="D-2", title="t", decision="d", elements=["class:Task", "REQ-1", "REQ-9"])
    )

    found = findings(model, "unknown-reference")

    assert [f.message for f in found] == ["D-2 refers to 'REQ-9', which does not exist"]


def test_duplicate_decisions() -> None:
    model = todo_model()
    model.decisions += [
        Decision(id="D-2", title="Task is an Entity!", decision="Other wording"),
        Decision(
            id="D-3",
            title="Entity for tasks",
            decision="Model Task as an entity with an id.",
            elements=["class:Task"],
        ),
        Decision(id="D-4", title="Store tasks in JSON", decision="Use a JSON file"),
    ]
    found = findings(model, "duplicate-decision")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("D-2", "warning", None),
        ("D-3", "warning", None),
    ]
    assert "D-1" in found[0].message


def test_orphan_elements() -> None:
    model = todo_model()
    model.actors.append(Actor(name="Admin"))
    model.components.append(Component(name="Mailer", kind="external"))
    found = findings(model, "orphan-element")
    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("actor:Admin", "warning", "usecases"),
        ("component:Mailer", "warning", "architecture"),
    ]
    model.nodes = []
    assert [f.element for f in findings(model, "orphan-element")] == ["actor:Admin"]


def test_a_component_dependency_cycle_is_an_architecture_error() -> None:
    """Found in the expenses walkthrough: storage was made to depend back on the core that
    uses it. P2 accepted the design and only P4 refused it as a component cycle."""
    model = todo_model()
    model.components[1].depends_on = ["TodoCli"]

    found = findings(model, "component-cycle")

    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("component:Storage", "error", "architecture")
    ]
    assert "Storage -> TodoCli -> Storage" in found[0].message

    model.components[1].depends_on = []
    assert findings(model, "component-cycle") == []


def test_class_usage_across_components_needs_a_component_dependency() -> None:
    """Found in the P1-P7 walkthrough: P4 could not satisfy a design where TaskRepository
    (component Storage) uses Task (component Domain) but Storage does not depend on Domain."""
    model = todo_model()
    storage = next(c for c in model.components if c.name == "Storage")
    storage.classes = ["TaskRepository"]
    model.components.append(Component(name="Domain", kind="library", classes=["Task"]))

    found = findings(model, "component-dependency")

    assert {(f.element, f.severity, f.stage) for f in found} == {
        ("component:Storage", "error", "architecture"),  # aggregation TaskRepository → Task
        ("component:TodoCli", "error", "architecture"),  # sequence TaskService → Task
    }
    assert "Domain" in found[0].message

    storage.depends_on = ["Domain"]
    next(c for c in model.components if c.name == "TodoCli").depends_on.append("Domain")
    assert findings(model, "component-dependency") == []


def with_external_mailer(model: DesignModel) -> None:
    model.classes.append(DesignClass(name="MailApi", stereotype="external"))
    model.components.append(Component(name="Mailer", kind="external", classes=["MailApi"]))
    model.components[1].depends_on.append("Mailer")  # Storage → Mailer


def test_an_external_dependency_needs_a_local_interface_already_in_the_design() -> None:
    """Found in the tic-tac-toe walkthrough: the design was approved and only the start of P4
    said 'component BrowserPersistence needs a local interface for BrowserStorage'. The rule
    belongs to the design, where 'Let aise fix them' can repair it."""
    found = findings(broken(with_external_mailer), "external-boundary")

    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("component:Storage", "error", "domain")
    ]
    assert "MailApi" in found[0].message


def test_a_local_interface_towards_the_external_class_is_the_boundary() -> None:
    def bounded(model: DesignModel) -> None:
        with_external_mailer(model)
        model.classes.append(DesignClass(name="MailGateway", stereotype="interface"))
        model.components[1].classes.append("MailGateway")
        model.relations.append(Relation(kind="dependency", source="MailGateway", target="MailApi"))

    assert findings(broken(bounded), "external-boundary") == []


def test_application_logic_hosted_in_the_browser_is_an_error() -> None:
    """Found in the tic-tac-toe walkthrough: the design ran the whole game as TypeScript in the
    browser (localStorage, static nginx), which aise's Python code generation cannot produce."""

    def in_browser(model: DesignModel) -> None:
        model.nodes[0].hosts.remove("TodoCli")
        model.nodes.append(Node(name="Browser", kind="browser", hosts=["TodoCli"]))

    found = findings(broken(in_browser), "logic-in-browser")

    assert [(f.element, f.severity, f.stage) for f in found] == [
        ("component:TodoCli", "error", "architecture")
    ]
    assert "server" in found[0].message


def test_a_ui_component_may_be_shown_in_the_browser() -> None:
    def ui_in_browser(model: DesignModel) -> None:
        model.components[0].kind = "ui"
        model.nodes.append(Node(name="Browser", kind="browser", hosts=["TodoCli"]))

    assert findings(broken(ui_in_browser), "logic-in-browser") == []
