"""Apply edit operations to a DesignModel. Pure: the input model is never changed.

Each edit applies completely or not at all: it runs on a copy, and an edit that names
something missing (or would duplicate a name) becomes an error instead of a partial change."""

import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from aise.phases.design.model import Decision, DesignClass, DesignModel, UseCase
from aise.phases.refinement.edits import (
    AddActor,
    AddAttribute,
    AddClass,
    AddDecision,
    AddOperation,
    AddRelation,
    AddUseCase,
    Edit,
    RemoveActor,
    RemoveAttribute,
    RemoveClass,
    RemoveComponent,
    RemoveDecision,
    RemoveNode,
    RemoveOperation,
    RemoveRelation,
    RemoveSequence,
    RemoveUseCase,
    RenameActor,
    RenameClass,
    RenameComponent,
    SetComponent,
    SetNode,
    SetSequence,
    UpdateAttribute,
    UpdateClass,
    UpdateDecision,
    UpdateOperation,
    UpdateUseCase,
)


class EditError(Exception):
    """An edit that cannot be applied to the current model."""


class Applied(BaseModel):
    model: DesignModel
    effects: list[str] = []  # what each successful edit did, for the developer
    errors: list[str] = []  # edits that could not be applied (nothing of them was applied)
    succeeded: list[int] = []  # indices of the edits that were applied


def apply(model: DesignModel, edits: list[Edit], highest: dict[str, int] | None = None) -> Applied:
    """`highest`: highest UC/D numbers ever used (from history), so new IDs are never reused."""
    current = model.model_copy(deep=True)
    effects: list[str] = []
    errors: list[str] = []
    succeeded: list[int] = []
    counters = _counters(model, highest or {})
    for index, edit in enumerate(edits):
        candidate = current.model_copy(deep=True)
        try:
            effects.append(_apply_one(candidate, edit, counters))
        except EditError as exc:
            errors.append(f"{edit.op}: {exc}")
            continue
        current = candidate
        succeeded.append(index)
    return Applied(model=current, effects=effects, errors=errors, succeeded=succeeded)


def _counters(model: DesignModel, highest: dict[str, int]) -> dict[str, int]:
    counters = dict(highest)
    for prefix, ids in (
        ("UC", [u.id for u in model.use_cases]),
        ("D", [d.id for d in model.decisions]),
    ):
        for found in ids:
            match = re.fullmatch(rf"{prefix}-([1-9][0-9]*)", found)
            if match:
                counters[prefix] = max(counters.get(prefix, 0), int(match[1]))
    return counters


def _find[T](items: list[T], key: Callable[[T], str], name: str, what: str) -> T:
    for item in items:
        if key(item) == name:
            return item
    raise EditError(f"there is no {what} '{name}'")


def _absent[T](items: list[T], key: Callable[[T], str], name: str, what: str) -> None:
    if any(key(item) == name for item in items):
        raise EditError(f"a {what} '{name}' already exists")


def _update(target: BaseModel, edit: BaseModel, fields: tuple[str, ...]) -> None:
    for field in fields:
        value: Any = getattr(edit, field)
        if value is not None:
            setattr(target, field, value)


def _apply_one(model: DesignModel, edit: Edit, counters: dict[str, int]) -> str:
    match edit:
        case AddActor(actor=actor):
            _absent(model.actors, lambda a: a.name, actor.name, "actor")
            model.actors.append(actor)
            return f"added actor {actor.name}"
        case RenameActor(old=old, new=new):
            _absent(model.actors, lambda a: a.name, new, "actor")
            _find(model.actors, lambda a: a.name, old, "actor").name = new
            for use_case in model.use_cases:
                use_case.actors = [new if a == old else a for a in use_case.actors]
            _rename_participant(model, old, new)
            _rename_address(model, "actor", old, new)
            return f"renamed actor {old} → {new}"
        case RemoveActor(name=name):
            model.actors.remove(_find(model.actors, lambda a: a.name, name, "actor"))
            for use_case in model.use_cases:
                use_case.actors = [a for a in use_case.actors if a != name]
            return f"removed actor {name}"

        case AddUseCase():
            counters["UC"] = counters.get("UC", 0) + 1
            use_case = UseCase(
                id=f"UC-{counters['UC']}",
                name=edit.name,
                actors=edit.actors,
                requirements=edit.requirements,
                description=edit.description,
            )
            model.use_cases.append(use_case)
            return f"added use case {use_case.id} ({use_case.name})"
        case UpdateUseCase(id=use_case_id):
            use_case = _find(model.use_cases, lambda u: u.id, use_case_id, "use case")
            _update(use_case, edit, ("name", "actors", "requirements", "description"))
            return f"updated use case {use_case_id}"
        case RemoveUseCase(id=use_case_id):
            use_case = _find(model.use_cases, lambda u: u.id, use_case_id, "use case")
            model.use_cases.remove(use_case)
            return f"removed use case {use_case_id} ({use_case.name})"

        case AddClass(cls=cls):
            _absent(model.classes, lambda c: c.name, cls.name, "class")
            model.classes.append(cls)
            return f"added class {cls.name}"
        case RenameClass(old=old, new=new):
            _absent(model.classes, lambda c: c.name, new, "class")
            _find(model.classes, lambda c: c.name, old, "class").name = new
            _rename_class_references(model, old, new)
            return f"renamed class {old} → {new}"
        case UpdateClass(name=name):
            cls = _class(model, name)
            _update(cls, edit, ("stereotype", "description", "requirements"))
            return f"updated class {name}"
        case RemoveClass(name=name):
            model.classes.remove(_class(model, name))
            model.relations = [r for r in model.relations if name not in (r.source, r.target)]
            for component in model.components:
                component.classes = [c for c in component.classes if c != name]
            return f"removed class {name}"

        case AddAttribute(class_name=class_name, attribute=attribute):
            cls = _class(model, class_name)
            _absent(cls.attributes, lambda a: a.name, attribute.name, f"attribute of {class_name}")
            cls.attributes.append(attribute)
            return f"added attribute {class_name}.{attribute.name}"
        case UpdateAttribute(class_name=class_name, name=name, attribute=attribute):
            cls = _class(model, class_name)
            old_attr = _find(cls.attributes, lambda a: a.name, name, f"attribute {class_name}.")
            if attribute.name != name:
                _absent(cls.attributes, lambda a: a.name, attribute.name, "attribute")
            cls.attributes[cls.attributes.index(old_attr)] = attribute
            return f"updated attribute {class_name}.{name}"
        case RemoveAttribute(class_name=class_name, name=name):
            cls = _class(model, class_name)
            cls.attributes.remove(_find(cls.attributes, lambda a: a.name, name, "attribute"))
            return f"removed attribute {class_name}.{name}"

        case AddOperation(class_name=class_name, operation=operation):
            cls = _class(model, class_name)
            _absent(cls.operations, lambda o: o.name, operation.name, f"operation of {class_name}")
            cls.operations.append(operation)
            return f"added operation {class_name}.{operation.name}()"
        case UpdateOperation(class_name=class_name, name=name, operation=operation):
            cls = _class(model, class_name)
            old_op = _find(cls.operations, lambda o: o.name, name, f"operation {class_name}.")
            if operation.name != name:
                _absent(cls.operations, lambda o: o.name, operation.name, "operation")
            cls.operations[cls.operations.index(old_op)] = operation
            if operation.name != name:
                _rename_calls(model, class_name, name, operation.name)
            return f"updated operation {class_name}.{name}()"
        case RemoveOperation(class_name=class_name, name=name):
            cls = _class(model, class_name)
            cls.operations.remove(_find(cls.operations, lambda o: o.name, name, "operation"))
            return f"removed operation {class_name}.{name}()"

        case AddRelation(relation=relation):
            for end in (relation.source, relation.target):
                _class(model, end)
            if relation in model.relations:
                raise EditError("this relation already exists")
            model.relations.append(relation)
            return f"added {relation.kind} {relation.source} → {relation.target}"
        case RemoveRelation(source=source, target=target, kind=kind):
            found = [
                r for r in model.relations
                if (r.source, r.target, r.kind) == (source, target, kind)
            ]  # fmt: skip
            if not found:
                raise EditError(f"there is no {kind} {source} → {target}")
            model.relations = [r for r in model.relations if r not in found]
            return f"removed {kind} {source} → {target}"

        case SetSequence(sequence=sequence):
            sequence = sequence.model_copy(
                update={"use_case": _use_case_id(model, sequence.use_case)}
            )
            existing = [s for s in model.sequences if s.name == sequence.name]
            if existing:
                model.sequences[model.sequences.index(existing[0])] = sequence
                return f"replaced sequence {sequence.name}"
            model.sequences.append(sequence)
            return f"added sequence {sequence.name}"
        case RemoveSequence(name=name):
            model.sequences.remove(_find(model.sequences, lambda s: s.name, name, "sequence"))
            return f"removed sequence {name}"

        case SetComponent(component=component):
            existing_c = [c for c in model.components if c.name == component.name]
            if existing_c:
                model.components[model.components.index(existing_c[0])] = component
                return f"replaced component {component.name}"
            model.components.append(component)
            return f"added component {component.name}"
        case RenameComponent(old=old, new=new):
            _absent(model.components, lambda c: c.name, new, "component")
            _find(model.components, lambda c: c.name, old, "component").name = new
            for component in model.components:
                component.depends_on = [new if d == old else d for d in component.depends_on]
            for node in model.nodes:
                node.hosts = [new if h == old else h for h in node.hosts]
            _rename_participant(model, old, new)
            _rename_address(model, "component", old, new)
            return f"renamed component {old} → {new}"
        case RemoveComponent(name=name):
            model.components.remove(_find(model.components, lambda c: c.name, name, "component"))
            for component in model.components:
                component.depends_on = [d for d in component.depends_on if d != name]
            for node in model.nodes:
                node.hosts = [h for h in node.hosts if h != name]
            return f"removed component {name}"

        case SetNode(node=node):
            existing_n = [n for n in model.nodes if n.name == node.name]
            if existing_n:
                model.nodes[model.nodes.index(existing_n[0])] = node
                return f"replaced node {node.name}"
            model.nodes.append(node)
            return f"added node {node.name}"
        case RemoveNode(name=name):
            model.nodes.remove(_find(model.nodes, lambda n: n.name, name, "node"))
            for node in model.nodes:
                node.connects_to = [link for link in node.connects_to if link.node != name]
            return f"removed node {name}"

        case AddDecision():
            counters["D"] = counters.get("D", 0) + 1
            fields = edit.model_dump(exclude={"op"})
            decision = Decision(id=f"D-{counters['D']}", **fields)
            model.decisions.append(decision)
            return f"recorded decision {decision.id} ({decision.title})"
        case UpdateDecision(id=decision_id):
            decision = _find(model.decisions, lambda d: d.id, decision_id, "decision")
            _update(
                decision,
                edit,
                ("title", "context", "decision", "alternatives", "consequences", "elements",
                 "requirements"),
            )  # fmt: skip
            return f"updated decision {decision_id}"
        case RemoveDecision(id=decision_id):
            decision = _find(model.decisions, lambda d: d.id, decision_id, "decision")
            model.decisions.remove(decision)
            return f"removed decision {decision_id} ({decision.title})"
    raise EditError(f"unknown edit {edit.op}")  # pragma: no cover - the union is exhaustive


def _rename_participant(model: DesignModel, old: str, new: str) -> None:
    """Sequence participants and step ends (actors, classes and components can take part)."""
    for sequence in model.sequences:
        sequence.participants = [new if p == old else p for p in sequence.participants]
        for step in sequence.steps:
            step.source = new if step.source == old else step.source
            step.target = new if step.target == old else step.target


def _rename_address(model: DesignModel, kind: str, old: str, new: str) -> None:
    """Element addresses in decisions, e.g. class:Task → class:TodoItem."""
    for decision in model.decisions:
        decision.elements = [
            f"{kind}:{new}" if e == f"{kind}:{old}" else e for e in decision.elements
        ]


def _rename_class_references(model: DesignModel, old: str, new: str) -> None:
    word = re.compile(rf"\b{re.escape(old)}\b")
    for relation in model.relations:
        relation.source = new if relation.source == old else relation.source
        relation.target = new if relation.target == old else relation.target
    _rename_participant(model, old, new)
    for sequence in model.sequences:  # constructor calls: Task(title) → TodoItem(title)
        for step in sequence.steps:
            if step.target == new and step.kind in ("call", "async"):
                step.message = re.sub(
                    rf"^(\s*){re.escape(old)}(\s*\()", rf"\g<1>{new}\2", step.message
                )
    for component in model.components:
        component.classes = [new if c == old else c for c in component.classes]
    _rename_address(model, "class", old, new)
    for cls in model.classes:  # types: list[Task] → list[TodoItem]
        for attribute in cls.attributes:
            attribute.type = word.sub(new, attribute.type)
        for operation in cls.operations:
            for parameter in operation.parameters:
                parameter.type = word.sub(new, parameter.type)
            if operation.returns:
                operation.returns = word.sub(new, operation.returns)


def _rename_calls(model: DesignModel, class_name: str, old: str, new: str) -> None:
    """Calls to a renamed operation of `class_name`: complete(task_id) → finish(task_id)."""
    call = re.compile(rf"^(\s*){re.escape(old)}(\s*\()")
    for sequence in model.sequences:
        for step in sequence.steps:
            if step.target == class_name and step.kind in ("call", "async"):
                step.message = call.sub(rf"\g<1>{new}\2", step.message)


def _class(model: DesignModel, name: str) -> DesignClass:
    return _find(model.classes, lambda c: c.name, name, "class")


def _use_case_id(model: DesignModel, reference: str) -> str:
    """A UC-n, or the name of a use case (one added in the same change has no known ID yet)."""
    if any(u.id == reference for u in model.use_cases):
        return reference
    named = [u.id for u in model.use_cases if u.name == reference]
    if len(named) == 1:
        return named[0]
    raise EditError(f"there is no use case '{reference}'")
