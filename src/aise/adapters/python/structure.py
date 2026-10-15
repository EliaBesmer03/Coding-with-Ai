"""Python source → CodeModel with `ast` only. The analysed code is never imported or executed."""

import ast
from collections.abc import Mapping
from typing import Literal

from aise.adapters.codemodel import (
    Attribute,
    ClassModel,
    CodeModel,
    Function,
    FunctionKind,
    Import,
    ModuleModel,
    Param,
    ParseIssue,
    Visibility,
)

DATACLASS_DECORATORS = {"dataclass", "dataclasses.dataclass"}
ABSTRACT_BASES = {"ABC", "abc.ABC"}
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def build_code_model(files: Mapping[str, str]) -> CodeModel:
    sources = sorted(p for p in files if p.startswith("src/") and p.endswith(".py"))
    project_modules = {module_name(p) for p in sources}
    modules: list[ModuleModel] = []
    issues: list[ParseIssue] = []
    for path in sources:
        try:
            tree = ast.parse(files[path], filename=path)
        except SyntaxError as exc:
            issues.append(ParseIssue(path=path, line=exc.lineno or 1, message=exc.msg))
            continue
        except (ValueError, RecursionError, MemoryError) as exc:
            issues.append(ParseIssue(path=path, line=1, message=f"cannot parse: {exc}"))
            continue
        modules.append(_ModuleBuilder(path, tree, project_modules).build())
    return CodeModel(modules=modules, issues=issues)


def module_name(path: str) -> str:
    parts = path.removeprefix("src/").removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def visibility(name: str) -> Visibility:
    if name.startswith("__") and not name.endswith("__"):
        return "private"
    return "protected" if name.startswith("_") and not name.startswith("__") else "public"


class _ModuleBuilder:
    def __init__(self, path: str, tree: ast.Module, project_modules: set[str]) -> None:
        self.path = path
        self.tree = tree
        self.name = module_name(path)
        self.project_modules = project_modules

    def build(self) -> ModuleModel:
        return ModuleModel(
            path=self.path,
            name=self.name,
            imports=self._imports(),
            functions=[
                _function(node, owner=None)
                for node in self.tree.body
                if isinstance(node, FunctionNode)
            ],
            classes=[
                self._class(node) for node in self.tree.body if isinstance(node, ast.ClassDef)
            ],
        )

    def _imports(self) -> list[Import]:
        imports = []
        for node in ast.walk(self.tree):  # includes imports inside functions
            if isinstance(node, ast.Import):
                imports += [
                    Import(
                        module=alias.name,
                        names=[],
                        internal=self._internal(alias.name),
                        line=node.lineno,
                    )
                    for alias in node.names
                ]
            elif isinstance(node, ast.ImportFrom):
                module = self._absolute(node)
                imports.append(
                    Import(
                        module=module,
                        names=[alias.name for alias in node.names],
                        internal=self._internal(module),
                        line=node.lineno,
                    )
                )
        return sorted(imports, key=lambda i: i.line)

    def _absolute(self, node: ast.ImportFrom) -> str:
        if node.level == 0:
            return node.module or ""
        package = self.name.split(".")
        if not self.path.endswith("__init__.py"):
            package = package[:-1]
        base = package[: len(package) - (node.level - 1)]
        return ".".join([*base, *([node.module] if node.module else [])])

    def _internal(self, module: str) -> bool:
        return module in self.project_modules or any(
            name.startswith(f"{module}.") for name in self.project_modules
        )

    def _class(self, node: ast.ClassDef) -> ClassModel:
        bases = [ast.unparse(base) for base in node.bases]
        decorators = [_decorator_name(d) for d in node.decorator_list]
        is_dataclass = any(d in DATACLASS_DECORATORS for d in decorators)
        methods = [
            _function(child, owner=node.name)
            for child in node.body
            if isinstance(child, FunctionNode)
        ]
        return ClassModel(
            name=node.name,
            qualname=f"{self.name}.{node.name}",
            module=self.name,
            bases=bases,
            is_dataclass=is_dataclass,
            is_abstract=any(b in ABSTRACT_BASES for b in bases)
            or any("abstractmethod" in m.decorators for m in methods),
            is_enum=any(b.split(".")[-1].endswith(("Enum", "Flag")) for b in bases),
            attributes=_attributes(node, is_dataclass, {m.name for m in methods}),
            methods=methods,
            line=node.lineno,
        )


def _decorator_name(node: ast.expr) -> str:
    return ast.unparse(node.func if isinstance(node, ast.Call) else node)


def _function(node: FunctionNode, owner: str | None) -> Function:
    decorators = [_decorator_name(d) for d in node.decorator_list]
    kind: FunctionKind
    if owner is None:
        kind = "function"
    elif "staticmethod" in decorators:
        kind = "staticmethod"
    elif "classmethod" in decorators:
        kind = "classmethod"
    elif any(d == "property" or d.endswith((".setter", ".getter", ".deleter")) for d in decorators):
        kind = "property"
    else:
        kind = "method"
    return Function(
        name=node.name,
        qualname=f"{owner}.{node.name}" if owner else node.name,
        params=_params(node.args, skip_first=kind in ("method", "classmethod", "property")),
        returns=ast.unparse(node.returns) if node.returns else None,
        decorators=decorators,
        kind=kind,
        visibility=visibility(node.name),
        is_async=isinstance(node, ast.AsyncFunctionDef),
        line=node.lineno,
    )


def _params(args: ast.arguments, skip_first: bool) -> list[Param]:
    positional = [*args.posonlyargs, *args.args]
    if skip_first and positional:
        positional = positional[1:]

    def param(arg: ast.arg, prefix: str = "") -> Param:
        annotation = ast.unparse(arg.annotation) if arg.annotation else None
        return Param(name=f"{prefix}{arg.arg}", annotation=annotation)

    params = [param(a) for a in positional]
    if args.vararg:
        params.append(param(args.vararg, "*"))
    params += [param(a) for a in args.kwonlyargs]
    if args.kwarg:
        params.append(param(args.kwarg, "**"))
    return params


def _attributes(node: ast.ClassDef, is_dataclass: bool, methods: set[str]) -> list[Attribute]:
    found: dict[str, Attribute] = {}

    def add(
        name: str, annotation: str | None, scope: Literal["class", "instance"], line: int
    ) -> None:
        if name in methods or (name.startswith("__") and name.endswith("__")):
            return
        if name in found:
            if found[name].annotation is None and annotation is not None:
                found[name] = found[name].model_copy(update={"annotation": annotation})
            return
        found[name] = Attribute(
            name=name,
            annotation=annotation,
            scope=scope,
            visibility=visibility(name),
            line=line,
        )

    for child in node.body:
        if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
            scope: Literal["class", "instance"] = "instance" if is_dataclass else "class"
            add(child.target.id, ast.unparse(child.annotation), scope, child.lineno)
        elif isinstance(child, ast.Assign):
            for target in child.targets:
                if isinstance(target, ast.Name):
                    add(target.id, None, "class", child.lineno)

    for child in node.body:
        if not isinstance(child, FunctionNode) or not child.args.args:
            continue
        if any(_decorator_name(d) in ("staticmethod", "classmethod") for d in child.decorator_list):
            continue
        receiver = child.args.args[0].arg
        param_hints = {
            a.arg: ast.unparse(a.annotation)
            for a in [*child.args.args, *child.args.kwonlyargs]
            if a.annotation
        }
        statements = [n for n in ast.walk(child) if isinstance(n, ast.stmt)]
        for statement in sorted(statements, key=lambda n: n.lineno):
            for attribute, annotation in _self_assignments(statement, receiver, param_hints):
                add(attribute, annotation, "instance", statement.lineno)
    return list(found.values())


def _self_assignments(
    statement: ast.AST, receiver: str, param_hints: dict[str, str]
) -> list[tuple[str, str | None]]:
    """`self.x: T = …` → (x, T); `self.x = param` → (x, param's hint); `self.x = …` → (x, None)."""

    def is_self_attribute(node: ast.expr) -> bool:
        return (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == receiver
        )

    if isinstance(statement, ast.AnnAssign) and is_self_attribute(statement.target):
        assert isinstance(statement.target, ast.Attribute)
        return [(statement.target.attr, ast.unparse(statement.annotation))]
    if isinstance(statement, ast.Assign):
        hint = None
        if isinstance(statement.value, ast.Name):
            hint = param_hints.get(statement.value.id)
        return [
            (t.attr, hint)
            for t in statement.targets
            if isinstance(t, ast.Attribute) and is_self_attribute(t)
        ]
    if isinstance(statement, ast.AugAssign) and is_self_attribute(statement.target):
        assert isinstance(statement.target, ast.Attribute)
        return [(statement.target.attr, None)]
    return []
