"""Repair drift in either direction, deterministically.

Design follows code: typed P3 design edits computed from the code model, validated by applying
them to the current design (the same `apply` P3 uses when the developer accepts).
Code follows design: a P4 revision instruction rendered from the drift items (no model text).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from aise.adapters import Attribute as CodeAttribute
from aise.adapters import ClassModel, CodeModel, Function
from aise.phases.design.model import (
    Attribute,
    DesignClass,
    DesignModel,
    Operation,
    Parameter,
    Stereotype,
    Visibility,
)
from aise.phases.maintenance.drift import visible_name
from aise.phases.maintenance.models import DriftItem
from aise.phases.refinement.apply import apply
from aise.phases.refinement.edits import (
    AddAttribute,
    AddClass,
    AddOperation,
    Edit,
    RemoveAttribute,
    RemoveClass,
    RemoveOperation,
    UpdateAttribute,
    UpdateOperation,
)

DESCRIPTION = "Added from the code by aise maintenance (design follows code)."
_SUFFIX_STEREOTYPES: tuple[tuple[str, Stereotype], ...] = (
    ("Repository", "repository"),
    ("Controller", "controller"),
    ("Service", "service"),
)


@dataclass
class DesignSync:
    edits: list[Edit] = field(default_factory=list)
    effects: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # items that need code_follows_design
    design: DesignModel | None = None  # the design after applying the edits


def design_edits_from_code(
    design: DesignModel,
    model: CodeModel,
    items: Sequence[DriftItem],
    highest: dict[str, int] | None = None,
) -> DesignSync:
    """Typed edits that make the class diagram match the code for every syncable item."""
    classes = {c.name: c for c in model.classes()}
    designed = {c.name: c for c in design.classes}
    edits: list[Edit] = []
    skipped: list[str] = []
    for item in items:
        if "design_follows_code" not in item.repair:
            skipped.append(f"{item.subject}: {item.message}")
            continue
        class_name, _, member = item.subject.removeprefix("class:").partition(".")
        code_class = classes.get(class_name)
        edit: Edit | None = None
        if item.rule == "class-extra" and code_class is not None:
            edit = AddClass(cls=design_class(code_class))
        elif item.rule == "class-missing" and class_name in designed:
            edit = RemoveClass(name=class_name)
        elif item.rule == "operation-extra" and code_class is not None:
            method = _method(code_class, member)
            if method is not None:
                edit = AddOperation(class_name=class_name, operation=operation(method))
        elif item.rule == "operation-missing":
            edit = RemoveOperation(class_name=class_name, name=member)
        elif item.rule in ("operation-signature", "operation-visibility") and code_class:
            method = _method(code_class, member)
            if method is not None:
                edit = UpdateOperation(
                    class_name=class_name, name=member, operation=operation(method)
                )
        elif item.rule == "attribute-extra" and code_class is not None:
            edit = AddAttribute(class_name=class_name, attribute=attribute(code_class, member))
        elif item.rule == "attribute-missing":
            edit = RemoveAttribute(class_name=class_name, name=member)
        elif item.rule in ("attribute-type", "attribute-visibility") and code_class:
            edit = UpdateAttribute(
                class_name=class_name, name=member, attribute=attribute(code_class, member)
            )
        if edit is None:
            skipped.append(f"{item.subject}: no design edit can express this ({item.rule})")
        else:
            edits.append(edit)
    applied = apply(design, edits, highest)
    kept = [edits[index] for index in applied.succeeded]
    skipped += [f"design edit not applicable: {error}" for error in applied.errors]
    return DesignSync(
        edits=kept,
        effects=list(applied.effects),
        skipped=skipped,
        design=applied.model if kept else None,
    )


def design_class(code_class: ClassModel) -> DesignClass:
    operations = [
        operation(method)
        for method in code_class.methods
        if not method.name.startswith("__") and method.kind != "property"
    ]
    attributes = [attribute(code_class, visible_name(a.name)) for a in code_class.attributes] + [
        Attribute(name=visible_name(m.name), type=m.returns or "Any", visibility=_visibility(m))
        for m in code_class.methods
        if m.kind == "property"
    ]
    return DesignClass(
        name=code_class.name,
        stereotype=_stereotype(code_class),
        description=DESCRIPTION,
        attributes=_unique_named(attributes),
        operations=_unique_named(operations),
    )


def operation(method: Function) -> Operation:
    returns = method.returns if method.returns not in (None, "None") else None
    return Operation(
        name=visible_name(method.name),
        parameters=[
            Parameter(name=param.name.lstrip("*"), type=param.annotation or "Any")
            for param in method.params
        ],
        returns=returns,
        visibility=_visibility(method),
    )


def attribute(code_class: ClassModel, name: str) -> Attribute:
    found: CodeAttribute | None = next(
        (a for a in code_class.attributes if visible_name(a.name) == name), None
    )
    if found is not None:
        return Attribute(name=name, type=found.annotation or "Any", visibility=_visibility(found))
    prop = _method(code_class, name)
    if prop is not None:
        return Attribute(name=name, type=prop.returns or "Any", visibility=_visibility(prop))
    return Attribute(name=name, type="Any")


def code_instruction(items: Sequence[DriftItem]) -> str:
    """A deterministic P4 revision instruction: make the code follow the approved design."""
    lines = [
        "Make the code follow the approved design again (P7 drift repair, code follows design).",
        "Change only what these drift findings require; keep every trace tag accurate:",
    ]
    for item in items:
        if item.layer == "code_design":
            action = "remove it from the code, or keep it private if other code needs it"
        elif item.rule.endswith("-missing"):
            action = "add it to the code exactly as the design specifies"
        else:
            action = "change the code so it matches the design"
        where = f" ({item.path})" if item.path else ""
        lines.append(f"- [{item.rule}] {item.subject}{where}: {item.message} → {action}.")
    return "\n".join(lines)


def _method(code_class: ClassModel, name: str) -> Function | None:
    return next((m for m in code_class.methods if visible_name(m.name) == name), None)


def _visibility(element: Function | CodeAttribute) -> Visibility:
    return element.visibility


def _stereotype(code_class: ClassModel) -> Stereotype:
    name = code_class.name
    if code_class.is_enum:
        return "enum"
    if code_class.is_abstract or name.endswith(("Port", "Interface", "Protocol")):
        return "interface"
    for suffix, stereotype in _SUFFIX_STEREOTYPES:
        if name.endswith(suffix):
            return stereotype
    return "value" if code_class.is_dataclass else "entity"


def _unique_named[T: (Attribute, Operation)](items: list[T]) -> list[T]:
    seen: set[str] = set()
    result = []
    for item in items:
        if item.name not in seen:
            seen.add(item.name)
            result.append(item)
    return result
