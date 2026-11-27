"""Deterministic static checks for an in-memory generated code base."""

import ast
import io
import re
import tokenize
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from aise.adapters import ClassModel, CodeModel
from aise.phases.codegen.models import CodeFinding, CodePlan
from aise.phases.codegen.trace_checks import trace_findings
from aise.phases.design.model import Component, DesignModel
from aise.store.requirements import RequirementsDoc

_DEFINITION = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
_FUNCTION = ast.FunctionDef | ast.AsyncFunctionDef
_INCOMPLETE_COMMENT = re.compile(r"\b(?:TODO|FIXME)\b", re.IGNORECASE)
_SECRET_NAME = re.compile(
    r"(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)",
    re.IGNORECASE,
)
_SECRET_VALUE = re.compile(
    r"(?:-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{12,})"
)
_DYNAMIC_IMPORT_CALLS = {
    "__import__",
    "builtins.__import__",
    "importlib.import_module",
    "import_module",
    "importlib.util.spec_from_file_location",
    "spec_from_file_location",
    "importlib.machinery.SourceFileLoader",
    "SourceFileLoader",
    "runpy.run_module",
    "runpy.run_path",
}
_DYNAMIC_EXECUTION_CALLS = {
    "eval",
    "exec",
    "compile",
    "builtins.eval",
    "builtins.exec",
    "builtins.compile",
}


def check_code_and_types(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    model: CodeModel,
) -> list[CodeFinding]:
    """The structural checks plus a mypy type check (see type_checks.py); P4 uses this."""
    from aise.phases.codegen.type_checks import type_findings

    return [*check_code(plan, design, requirements, files, model), *type_findings(files, model)]


def check_code(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    model: CodeModel,
) -> list[CodeFinding]:
    """Return stable errors for incomplete or unsafe generated source without executing it."""
    findings = [
        *_inventory_findings(plan, files, model),
        *_model_quality_findings(design, model),
        *_duplicate_attribute_findings(design, files),
        *_alignment_findings(design, model),
        *_relation_findings(design, model),
        *_component_findings(plan, design, model),
        *_sequence_findings(design, model),
        *trace_findings(plan, design, requirements, files, model),
    ]
    interface_names = {item.name for item in design.classes if item.stereotype == "interface"}
    parse_error_paths = {issue.path for issue in model.issues}
    for path in _source_paths(files):
        if path in parse_error_paths:
            continue
        try:
            tree = ast.parse(files[path], filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue  # the adapter-owned CodeModel reports parser failures
        findings += _placeholder_findings(path, files[path], tree, interface_names)
        findings += _safety_findings(path, tree)
    return _stable_findings(findings)


def check_generation_design(design: DesignModel) -> list[CodeFinding]:
    """Reject approved component boundaries that source generation cannot represent."""
    found: list[CodeFinding] = []
    components = {item.name: item for item in design.components}
    design_classes = {item.name: item for item in design.classes}
    for component in design.components:
        if component.kind == "external":
            continue
        local_interfaces = {
            name
            for name in component.classes
            if name in design_classes and design_classes[name].stereotype == "interface"
        }
        for dependency in component.depends_on:
            target = components.get(dependency)
            has_boundary = target is not None and any(
                relation.source in local_interfaces and relation.target in target.classes
                for relation in design.relations
            )
            if target is not None and target.kind == "external" and not has_boundary:
                found.append(
                    _error(
                        "external-boundary",
                        f"component {component.name} needs a local interface for {dependency}",
                        element=f"component:{component.name}",
                        design_ref=f"component:{dependency}",
                    )
                )
    return _stable_findings(found)


def _inventory_findings(
    plan: CodePlan, files: Mapping[str, str], model: CodeModel
) -> list[CodeFinding]:
    found = [
        _error(
            "parse-error",
            f"Python parser failed at line {issue.line}: {issue.message}",
            path=issue.path,
        )
        for issue in model.issues
    ]
    planned = {file.path for unit in plan.units for file in unit.files}
    for path in sorted(planned - set(files)):
        found.append(_error("missing-planned-file", "planned generated file is missing", path=path))
    planned_python = {
        file.path for unit in plan.units for file in unit.files if file.kind == "python"
    }
    for path in sorted(set(_source_paths(files)) - planned_python):
        found.append(
            _error("unplanned-source", "generated Python source is not in the plan", path=path)
        )
    return found


def _model_quality_findings(design: DesignModel, model: CodeModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    for module in model.modules:
        for imported in module.imports:
            if "*" in imported.names:
                found.append(
                    _error(
                        "wildcard-import",
                        f"wildcard import at line {imported.line} hides the public contract",
                        path=module.path,
                        element=imported.module,
                    )
                )
        for function in [*module.functions, *(f for c in module.classes for f in c.methods)]:
            if function.visibility != "public":
                continue
            missing = [
                parameter.name for parameter in function.params if parameter.annotation is None
            ]
            if function.returns is None:
                missing.append("return")
            if missing:
                found.append(
                    _error(
                        "missing-annotation",
                        "public API is missing annotations for " + ", ".join(missing),
                        path=module.path,
                        element=function.qualname,
                    )
                )

    design_names = {item.name for item in design.classes}
    counts = Counter(item.name for item in model.classes() if item.name in design_names)
    for name, count in sorted(counts.items()):
        if count > 1:
            found.append(
                _error(
                    "duplicate-design-class",
                    f"approved design class has {count} source definitions",
                    element=name,
                    design_ref=f"class:{name}",
                )
            )
    return found


def _alignment_findings(design: DesignModel, model: CodeModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    classes_by_name: dict[str, list[ClassModel]] = {}
    for code_class in model.classes():
        classes_by_name.setdefault(code_class.name, []).append(code_class)

    for approved in sorted(design.classes, key=lambda item: item.name):
        matches = classes_by_name.get(approved.name, [])
        if approved.stereotype == "external":
            if matches:
                found.append(
                    _error(
                        "class-external",
                        "external design class must not be generated as local source",
                        element=approved.name,
                        design_ref=f"class:{approved.name}",
                    )
                )
            continue
        if not matches:
            found.append(
                _error(
                    "class-missing",
                    "approved design class has no source definition",
                    element=approved.name,
                    design_ref=f"class:{approved.name}",
                )
            )
            continue
        if len(matches) != 1:
            continue
        code_class = matches[0]
        path = _class_path(code_class, model)
        found += _stereotype_findings(approved.stereotype, code_class, path)

        for attribute in approved.attributes:
            element = f"{approved.name}.{attribute.name}"
            attribute_candidates = [
                item
                for item in code_class.attributes
                if _visible_name(item.name) == _visible_name(attribute.name)
            ]
            if not attribute_candidates:
                found.append(
                    _error(
                        "attribute-missing",
                        "approved design attribute has no source definition",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
                continue
            code_attribute = attribute_candidates[0]
            expected_visibility = _code_visibility(attribute.visibility)
            if code_attribute.visibility != expected_visibility:
                found.append(
                    _error(
                        "attribute-visibility",
                        f"expected {expected_visibility}, found {code_attribute.visibility}",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
            if code_attribute.annotation is None or not _types_compatible(
                attribute.type, code_attribute.annotation
            ):
                found.append(
                    _error(
                        "attribute-type",
                        "expected "
                        f"{attribute.type}, found {code_attribute.annotation or 'untyped'}",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )

        for operation in approved.operations:
            element = f"{approved.name}.{operation.name}"
            method_candidates = [
                item
                for item in code_class.methods
                if _visible_name(item.name) == _visible_name(operation.name)
            ]
            if not method_candidates:
                found.append(
                    _error(
                        "operation-missing",
                        "approved design operation has no source definition",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
                continue
            if len(method_candidates) > 1:
                found.append(
                    _error(
                        "operation-duplicate",
                        f"approved operation has {len(method_candidates)} source definitions",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
                continue
            method = method_candidates[0]
            expected_visibility = _code_visibility(operation.visibility)
            if method.visibility != expected_visibility:
                found.append(
                    _error(
                        "operation-visibility",
                        f"expected {expected_visibility}, found {method.visibility}",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
            expected_parameters = [(item.name, item.type) for item in operation.parameters]
            actual_parameters = [(item.name.lstrip("*"), item.annotation) for item in method.params]
            parameters_match = len(expected_parameters) == len(actual_parameters) and all(
                expected_name == actual_name
                and actual_type is not None
                and _types_compatible(expected_type, actual_type)
                for (expected_name, expected_type), (actual_name, actual_type) in zip(
                    expected_parameters, actual_parameters, strict=True
                )
            )
            expected_return = operation.returns or "None"
            if (
                not parameters_match
                or method.returns is None
                or not _types_compatible(expected_return, method.returns)
            ):
                expected_signature = (
                    f"{operation.name}("
                    + ", ".join(f"{item.name}: {item.type}" for item in operation.parameters)
                    + f") -> {expected_return}"
                )
                actual_signature = (
                    f"{operation.name}("
                    + ", ".join(
                        f"{name}: {annotation or '<missing>'}"
                        for name, annotation in actual_parameters
                    )
                    + f") -> {method.returns or '<missing>'}"
                )
                found.append(
                    _error(
                        "operation-signature",
                        f"expected {expected_signature}, found {actual_signature}",
                        path=path,
                        element=element,
                        design_ref=f"class:{approved.name}",
                    )
                )
    return found


def _duplicate_attribute_findings(
    design: DesignModel, files: Mapping[str, str]
) -> list[CodeFinding]:
    approved = {
        item.name: {attribute.name for attribute in item.attributes}
        for item in design.classes
        if item.stereotype != "external"
    }
    found: list[CodeFinding] = []
    for path in _source_paths(files):
        try:
            tree = ast.parse(files[path], filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        for code_class in (item for item in tree.body if isinstance(item, ast.ClassDef)):
            expected = approved.get(code_class.name, set())
            counts: Counter[str] = Counter()
            for statement in code_class.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                    counts[_visible_name(statement.target.id)] += 1
                elif isinstance(statement, ast.Assign):
                    counts.update(
                        _visible_name(target.id)
                        for target in statement.targets
                        if isinstance(target, ast.Name)
                    )
            for name, count in sorted(counts.items()):
                if name in expected and count > 1:
                    found.append(
                        _error(
                            "attribute-duplicate",
                            f"approved attribute has {count} source declarations",
                            path=path,
                            element=f"{code_class.name}.{name}",
                            design_ref=f"class:{code_class.name}",
                        )
                    )
    return found


def _stereotype_findings(stereotype: str, code_class: ClassModel, path: str) -> list[CodeFinding]:
    is_protocol = any(base.split(".")[-1] == "Protocol" for base in code_class.bases)
    mismatch = False
    if stereotype == "enum":
        mismatch = not code_class.is_enum
    elif stereotype == "interface":
        mismatch = not (code_class.is_abstract or is_protocol)
    else:
        mismatch = code_class.is_abstract or is_protocol or code_class.is_enum
    if not mismatch:
        return []
    return [
        _error(
            "stereotype-mismatch",
            f"{stereotype} is incompatible with the generated class shape",
            path=path,
            element=code_class.name,
            design_ref=f"class:{code_class.name}",
        )
    ]


def _relation_findings(design: DesignModel, model: CodeModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    code_relations = [
        (
            item.kind,
            item.source.split(".")[-1],
            item.target.split(".")[-1],
            item.multiplicity,
        )
        for item in model.relations
    ]
    local_classes = {item.name for item in design.classes if item.stereotype != "external"}
    import_pairs = _class_import_pairs(model)
    for relation in design.relations:
        if relation.source not in local_classes or relation.target not in local_classes:
            continue
        expected_kinds: set[str]
        if relation.kind in {"inheritance", "realization"}:
            expected_kinds = {"inheritance"}
        elif relation.kind in {"association", "aggregation", "composition"}:
            expected_kinds = {"association"}
        else:
            expected_kinds = {"dependency", "association", "inheritance"}
        candidates = [
            item
            for item in code_relations
            if item[0] in expected_kinds
            and item[1] == relation.source
            and item[2] == relation.target
        ]
        represented_by_import = (
            relation.kind == "dependency" and (relation.source, relation.target) in import_pairs
        )
        expected_multiplicity = _multiplicity(relation.target_multiplicity)
        if expected_multiplicity is not None and candidates:
            candidates = [item for item in candidates if item[3] == expected_multiplicity]
        if not candidates and not represented_by_import:
            found.append(
                _error(
                    "relation-missing",
                    f"approved {relation.kind} relation is not represented in source",
                    element=relation.kind,
                    design_ref=f"{relation.source}->{relation.target}",
                )
            )
    return found


def _class_import_pairs(model: CodeModel) -> set[tuple[str, str]]:
    modules = {module.name: module for module in model.modules}
    pairs: set[tuple[str, str]] = set()
    for source in model.modules:
        for imported in source.imports:
            targets = [
                module
                for name, module in modules.items()
                if imported.module == name or imported.module.startswith(f"{name}.")
            ]
            if not targets:
                continue
            target = max(targets, key=lambda item: len(item.name))
            target_names = {
                item.name
                for item in target.classes
                if not imported.names or item.name in imported.names
            }
            pairs.update(
                (source_class.name, target_name)
                for source_class in source.classes
                for target_name in target_names
            )
    return pairs


def _entry_modules(plan: CodePlan) -> set[str]:
    """Modules the program starts from: `python -m pkg.mod`, `pkg.mod:app`, the script callable.

    They are the composition root: they create the objects of the components below and wire
    them together, so they may import every component their own component reaches.
    """
    found: set[str] = set()
    if plan.script_callable:
        found.add(plan.script_callable.partition(":")[0])
    entrypoint = plan.runtime.entrypoint
    for index, argument in enumerate(entrypoint):
        if argument == "-m" and index + 1 < len(entrypoint):
            found.add(entrypoint[index + 1])
        module, colon, _ = argument.partition(":")
        if colon and module.startswith(f"{plan.package}."):
            found.add(module)
    return found


def _reachable_components(start: str, components: Mapping[str, Component]) -> set[str]:
    reachable: set[str] = set()
    pending = list(components[start].depends_on) if start in components else []
    while pending:
        name = pending.pop()
        if name in reachable:
            continue
        reachable.add(name)
        if name in components:
            pending.extend(components[name].depends_on)
    return reachable


def _component_findings(plan: CodePlan, design: DesignModel, model: CodeModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    path_component = {file.path: file.component for unit in plan.units for file in unit.files}
    module_component = {module.name: path_component.get(module.path) for module in model.modules}
    approved_class_components: dict[str, set[str]] = {}
    components = {item.name: item for item in design.components}
    entry_modules = _entry_modules(plan)
    for component in design.components:
        for class_name in component.classes:
            approved_class_components.setdefault(class_name, set()).add(component.name)

    for module in model.modules:
        actual_component = path_component.get(module.path)
        for code_class in module.classes:
            expected = approved_class_components.get(code_class.name)
            if expected and actual_component not in expected:
                found.append(
                    _error(
                        "class-component",
                        f"class is generated in {actual_component}, expected {sorted(expected)}",
                        path=module.path,
                        element=code_class.name,
                        design_ref=f"class:{code_class.name}",
                    )
                )
        if actual_component is None:
            continue
        source_component = components.get(actual_component)
        approved_dependencies = set(source_component.depends_on) if source_component else set()
        if module.name in entry_modules:
            approved_dependencies = _reachable_components(actual_component, components)
        for imported in module.imports:
            if not imported.internal:
                continue
            target_component = _imported_component(imported.module, module_component)
            if (
                target_component is not None
                and target_component != actual_component
                and target_component not in approved_dependencies
            ):
                found.append(
                    _error(
                        "component-import",
                        "internal import violates the approved component dependency direction",
                        path=module.path,
                        element=imported.module,
                        design_ref=f"{actual_component}->{target_component}",
                    )
                )

    found.extend(check_generation_design(design))
    return found


def _reachable_classes(start: str, related: Mapping[str, set[str]]) -> set[str]:
    reachable: set[str] = set()
    pending = list(related.get(start, ()))
    while pending:
        name = pending.pop()
        if name not in reachable:
            reachable.add(name)
            pending.extend(related.get(name, ()))
    return reachable


def _sequence_findings(design: DesignModel, model: CodeModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    local_names = {item.name for item in design.classes if item.stereotype != "external"}
    actor_names = {item.name for item in design.actors}
    classes = {item.name: item for item in model.classes()}
    related: dict[str, set[str]] = {}
    for item in model.relations:
        related.setdefault(item.source.split(".")[-1], set()).add(item.target.split(".")[-1])
    for sequence in design.sequences:
        for step in sequence.steps:
            if (
                step.kind not in {"call", "async"}
                or step.source not in local_names
                or step.target not in local_names
                or step.source in actor_names
                or step.target in actor_names
            ):
                continue
            # privacy is expressed by visibility: `_helper` and `__helper` name `helper`
            operation = _visible_name(_message_operation(step.message))
            element = f"{step.source}->{step.target}.{operation}"
            source_class = classes.get(step.source)
            calls = (
                [
                    call
                    for method in source_class.methods
                    if source_class is not None
                    for call in method.calls
                ]
                if source_class is not None
                else []
            )
            resolved = any(_call_matches(call.target, step.target, operation) for call in calls)
            if not resolved and operation in {step.target, "__init__"}:
                # a constructor step ("HabitSummary(...)", or a design operation named like
                # its class) is satisfied by constructing the class
                resolved = any(
                    (call.target or "").rsplit(".", 1)[-1] == step.target
                    or re.search(rf"(?<![\w.]){re.escape(step.target)}\s*\(", call.expression)
                    for call in calls
                )
            # The receiver of `expense.category.display_name()` or of a tuple-unpacked local has
            # no static type; accept the call when the target class is reachable through code
            # relations (Controller -> Service -> Expense -> Category), as a visible warning.
            dynamic = step.target in _reachable_classes(step.source, related) and any(
                call.target is None
                and re.search(rf"\.{re.escape(operation)}\s*\(", call.expression)
                for call in calls
            )
            if not resolved and dynamic:
                found.append(
                    _warning(
                        "dynamic-call",
                        f"sequence {sequence.name} uses best-effort dynamic dispatch for "
                        f"{step.source} -> {step.target}.{operation}",
                        element=element,
                        design_ref=f"sequence:{sequence.name}",
                    )
                )
            elif not resolved:
                found.append(
                    _error(
                        "sequence-call",
                        f"sequence {sequence.name} requires {step.source} to call "
                        f"{step.target}.{operation}",
                        element=element,
                        design_ref=f"sequence:{sequence.name}",
                    )
                )
            if step.kind == "async":
                target_class = classes.get(step.target)
                target_method = (
                    next(
                        (
                            method
                            for method in target_class.methods
                            if target_class is not None and _visible_name(method.name) == operation
                        ),
                        None,
                    )
                    if target_class is not None
                    else None
                )
                if target_method is None or not target_method.is_async:
                    found.append(
                        _error(
                            "async-target",
                            f"async sequence {sequence.name} requires async target "
                            f"{step.target}.{operation}",
                            element=f"{step.target}.{operation}",
                            design_ref=f"sequence:{sequence.name}",
                        )
                    )
    return found


def _message_operation(message: str) -> str:
    return message.partition("(")[0].strip()


def _call_matches(target: str | None, class_name: str, operation: str) -> bool:
    if target is None:
        return False
    owner, _, method = target.rpartition(".")
    return owner.rsplit(".", 1)[-1] == class_name and _visible_name(method) == operation


def _class_path(code_class: ClassModel, model: CodeModel) -> str:
    return next(module.path for module in model.modules if module.name == code_class.module)


def _visible_name(name: str) -> str:
    if name.startswith("__") and name.endswith("__"):
        return name
    return name.lstrip("_")


def _code_visibility(visibility: str) -> str:
    return "public" if visibility in {"public", "package"} else visibility


def _types_compatible(expected: str, actual: str) -> bool:
    return _type_key(expected) == _type_key(actual)


def _type_key(text: str) -> object:
    try:
        return _type_node(ast.parse(text, mode="eval").body)
    except SyntaxError:
        return ("raw", "".join(text.split()))


def _type_node(node: ast.expr) -> object:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return _type_key(node.value)
        if node.value is None:
            return ("name", "None")
    if isinstance(node, (ast.Name, ast.Attribute)):
        return ("name", ast.unparse(node).split(".")[-1])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        members = _union_type_members(node)
        return ("union", tuple(sorted((_type_node(item) for item in members), key=repr)))
    if isinstance(node, ast.Subscript):
        container = ast.unparse(node.value).split(".")[-1]
        items = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        if container == "Optional":
            values = [*items, ast.Constant(None)]
            return ("union", tuple(sorted((_type_node(item) for item in values), key=repr)))
        if container == "Union":
            return ("union", tuple(sorted((_type_node(item) for item in items), key=repr)))
        aliases = {
            "List": "list",
            "Dict": "dict",
            "Set": "set",
            "Tuple": "tuple",
            "FrozenSet": "frozenset",
            "Type": "type",
        }
        return (aliases.get(container, container), tuple(_type_node(item) for item in items))
    return ("raw", ast.unparse(node).replace(" ", ""))


def _union_type_members(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return [*_union_type_members(node.left), *_union_type_members(node.right)]
    return [node]


def _multiplicity(value: str) -> str | None:
    normalized = value.replace(" ", "")
    if not normalized:
        return None
    if normalized in {"*", "0..*", "1..*"}:
        return "*"
    if normalized in {"0..1", "?"}:
        return "0..1"
    return "1"


def _imported_component(
    imported_module: str, module_components: Mapping[str, str | None]
) -> str | None:
    matches = [
        (name, component)
        for name, component in module_components.items()
        if imported_module == name or imported_module.startswith(f"{name}.")
    ]
    if not matches:
        return None
    return max(matches, key=lambda item: len(item[0]))[1]


def _placeholder_findings(
    path: str, source: str, tree: ast.Module, interface_names: set[str]
) -> list[CodeFinding]:
    found: list[CodeFinding] = []

    def scan(body: list[ast.stmt], prefix: str, interface_context: bool) -> None:
        marker = _first_placeholder(body)
        if marker is not None and not interface_context:
            found.append(
                _error(
                    "placeholder",
                    f"incomplete implementation marker at line {getattr(marker, 'lineno', 1)}",
                    path=path,
                    element=prefix or "<module>",
                )
            )
        for statement in body:
            if isinstance(statement, ast.ClassDef):
                element = _qualified(prefix, statement.name)
                approved_interface = interface_context or statement.name in interface_names
                if _body_is_empty(statement.body) and not approved_interface:
                    found.append(
                        _error(
                            "placeholder",
                            f"concrete class has no implementation at line {statement.lineno}",
                            path=path,
                            element=element,
                        )
                    )
                scan(statement.body, element, approved_interface)
            elif isinstance(statement, _FUNCTION):
                element = _qualified(prefix, statement.name)
                if _body_is_empty(statement.body) and not interface_context:
                    found.append(
                        _error(
                            "placeholder",
                            f"concrete function has no implementation at line {statement.lineno}",
                            path=path,
                            element=element,
                        )
                    )
                scan(statement.body, element, interface_context)

    scan(tree.body, "", False)
    found += _comment_placeholder_findings(path, source, tree, interface_names)
    return found


def _first_placeholder(body: list[ast.stmt]) -> ast.AST | None:
    pending: list[ast.AST] = [*body]
    while pending:
        node = pending.pop(0)
        if isinstance(node, _DEFINITION):
            continue
        if _is_placeholder(node):
            return node
        if isinstance(node, ast.ExceptHandler) and all(isinstance(s, ast.Pass) for s in node.body):
            # `except SomeError: pass` deliberately ignores that error; it is not unfinished
            pending[0:0] = [node.type] if node.type is not None else []
            continue
        pending[0:0] = list(ast.iter_child_nodes(node))
    return None


def _is_placeholder(node: ast.AST) -> bool:
    if isinstance(node, ast.Pass):
        return True
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return node.value.value is Ellipsis
    if isinstance(node, ast.Call):
        return _call_name(node.func).split(".")[-1] == "NotImplementedError"
    if not isinstance(node, ast.Raise) or node.exc is None:
        return False
    exception = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return _call_name(exception).split(".")[-1] == "NotImplementedError"


def _body_is_empty(body: list[ast.stmt]) -> bool:
    meaningful = [
        statement
        for statement in body
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        )
    ]
    return not meaningful


@dataclass(frozen=True)
class _DefinitionRange:
    start: int
    end: int
    element: str
    approved_interface: bool


def _comment_placeholder_findings(
    path: str, source: str, tree: ast.Module, interface_names: set[str]
) -> list[CodeFinding]:
    definitions: list[_DefinitionRange] = []

    def collect(body: list[ast.stmt], prefix: str, interface_context: bool) -> None:
        for statement in body:
            if not isinstance(statement, _DEFINITION):
                continue
            element = _qualified(prefix, statement.name)
            approved = interface_context or (
                isinstance(statement, ast.ClassDef) and statement.name in interface_names
            )
            definitions.append(
                _DefinitionRange(
                    start=statement.lineno,
                    end=statement.end_lineno or statement.lineno,
                    element=element,
                    approved_interface=approved,
                )
            )
            collect(statement.body, element, approved)

    collect(tree.body, "", False)
    found: list[CodeFinding] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT or not _INCOMPLETE_COMMENT.search(token.string):
                continue
            line = token.start[0]
            owners = [item for item in definitions if item.start <= line <= item.end]
            owner = min(owners, key=lambda item: item.end - item.start) if owners else None
            if owner is not None and owner.approved_interface:
                continue
            found.append(
                _error(
                    "placeholder",
                    f"incomplete TODO/FIXME comment at line {line}",
                    path=path,
                    element=owner.element if owner else "<module>",
                )
            )
    except (IndentationError, tokenize.TokenError):
        pass
    return found


def _safety_findings(path: str, tree: ast.Module) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    consumed_secret_literals: set[int] = set()
    aliases = _import_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call = _resolved_call_name(node.func, aliases)
            if call in _DYNAMIC_EXECUTION_CALLS:
                found.append(
                    _error(
                        "unsafe-dynamic-execution",
                        f"dynamic execution through {call} at line {node.lineno}",
                        path=path,
                        element=call,
                    )
                )
            if call in _DYNAMIC_IMPORT_CALLS:
                found.append(
                    _error(
                        "unsafe-dynamic-import",
                        f"dynamic source loading through {call} at line {node.lineno}",
                        path=path,
                        element=call,
                    )
                )
            if any(
                keyword.arg == "shell"
                and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
                for keyword in node.keywords
            ):
                found.append(
                    _error(
                        "unsafe-shell",
                        f"shell=True at line {node.lineno} permits command injection",
                        path=path,
                        element=call or "call",
                    )
                )
            for keyword in node.keywords:
                if keyword.arg and _SECRET_NAME.search(keyword.arg):
                    secret = _literal_string(keyword.value)
                    if secret:
                        consumed_secret_literals.add(id(keyword.value))
                        found.append(_embedded_secret(path, keyword.arg, keyword.value.lineno))
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if value is None or not _literal_string(value):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                name = _assignment_name(target)
                if name is not None and _SECRET_NAME.search(name):
                    consumed_secret_literals.add(id(value))
                    found.append(_embedded_secret(path, name, node.lineno))
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                key_text = _literal_string(key) if key is not None else None
                if key_text and _SECRET_NAME.search(key_text) and _literal_string(value):
                    consumed_secret_literals.add(id(value))
                    found.append(_embedded_secret(path, key_text, value.lineno))

    for node in ast.walk(tree):
        literal = _literal_string(node)
        if literal and id(node) not in consumed_secret_literals and _SECRET_VALUE.search(literal):
            found.append(_embedded_secret(path, "literal", getattr(node, "lineno", 1)))
    return found


def _embedded_secret(path: str, element: str, line: int) -> CodeFinding:
    return _error(
        "embedded-secret",
        f"secret-looking value is embedded at line {line}; read it from the environment",
        path=path,
        element=element,
    )


def _assignment_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, (ast.Tuple, ast.List)):
        names = [_assignment_name(item) for item in node.elts]
        return ",".join(name for name in names if name) or None
    return None


def _literal_string(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip() or None
    return None


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        owner = _call_name(node.value)
        return f"{owner}.{node.attr}" if owner else node.attr
    return ""


def _resolved_call_name(node: ast.AST, aliases: Mapping[str, str]) -> str:
    name = _call_name(node)
    first, separator, remainder = name.partition(".")
    resolved = aliases.get(first, first)
    return f"{resolved}.{remainder}" if separator else resolved


def _import_aliases(tree: ast.Module) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for imported in node.names:
                if imported.asname:
                    aliases[imported.asname] = imported.name
                else:
                    root = imported.name.split(".", maxsplit=1)[0]
                    aliases[root] = root
        elif isinstance(node, ast.ImportFrom) and node.module:
            for imported in node.names:
                if imported.name == "*":
                    continue
                aliases[imported.asname or imported.name] = f"{node.module}.{imported.name}"
    return aliases


def _source_paths(files: Mapping[str, str]) -> list[str]:
    return sorted(path for path in files if path.startswith("src/") and path.endswith(".py"))


def _qualified(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def _stable_findings(findings: list[CodeFinding]) -> list[CodeFinding]:
    unique: dict[tuple[str, str, str, str, str, str], CodeFinding] = {}
    for finding in findings:
        key = (
            finding.path or "",
            finding.rule,
            finding.element or "",
            finding.design_ref or "",
            finding.severity,
            finding.message,
        )
        unique[key] = finding
    return [unique[key] for key in sorted(unique)]


def _error(
    rule: str,
    message: str,
    *,
    path: str | None = None,
    element: str | None = None,
    design_ref: str | None = None,
) -> CodeFinding:
    return CodeFinding(
        rule=rule,
        severity="error",
        message=message,
        path=path,
        element=element,
        design_ref=design_ref,
    )


def _warning(
    rule: str,
    message: str,
    *,
    path: str | None = None,
    element: str | None = None,
    design_ref: str | None = None,
) -> CodeFinding:
    return CodeFinding(
        rule=rule,
        severity="warning",
        message=message,
        path=path,
        element=element,
        design_ref=design_ref,
    )
