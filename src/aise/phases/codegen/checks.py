"""Deterministic static checks for an in-memory generated code base."""

import ast
import io
import re
import tokenize
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from aise.adapters import CodeModel
from aise.phases.codegen.models import CodeFinding, CodePlan
from aise.phases.design.model import DesignModel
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


def check_code(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    model: CodeModel,
) -> list[CodeFinding]:
    """Return stable errors for incomplete or unsafe generated source without executing it."""
    del requirements  # reserved for the traceability checks added in Task 7
    findings = [
        *_inventory_findings(plan, files, model),
        *_model_quality_findings(design, model),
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
