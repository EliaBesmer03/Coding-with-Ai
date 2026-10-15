"""Cross-module resolution: names → project qualnames, and the relations between classes."""

import ast
from typing import Literal

from aise.adapters.codemodel import ClassModel, ModuleModel, Relation

Multiplicity = Literal["1", "0..1", "*"]
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

_MANY = {
    "list", "List", "set", "Set", "frozenset", "FrozenSet", "tuple", "Tuple", "Sequence",
    "MutableSequence", "Iterable", "Iterator", "Collection", "deque", "Deque",
}  # fmt: skip
_MAPPINGS = {"dict", "Dict", "Mapping", "MutableMapping", "defaultdict", "DefaultDict"}


def absolute_module(path: str, module: str, node: ast.ImportFrom) -> str:
    """Absolute module name of `from <...> import` in the module `module` at `path`."""
    if node.level == 0:
        return node.module or ""
    package = module.split(".")
    if not path.endswith("__init__.py"):
        package = package[:-1]
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


class Scope:
    """What a name means inside one module: local name → fully qualified project name."""

    def __init__(self, module: ModuleModel, tree: ast.Module) -> None:
        self.names: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.names[alias.asname] = alias.name
                    else:
                        head = alias.name.split(".")[0]
                        self.names[head] = head
            elif isinstance(node, ast.ImportFrom):
                base = absolute_module(module.path, module.name, node)
                for alias in node.names:
                    self.names[alias.asname or alias.name] = f"{base}.{alias.name}"
        for function in module.functions:
            self.names[function.name] = f"{module.name}.{function.name}"
        for cls in module.classes:
            self.names[cls.name] = cls.qualname

    def qualify(self, dotted: str) -> str | None:
        head, _, rest = dotted.partition(".")
        base = self.names.get(head)
        if base is None:
            return None
        return f"{base}.{rest}" if rest else base


class Linker:
    def __init__(self, modules: list[ModuleModel], trees: dict[str, ast.Module]) -> None:
        self.modules = modules
        self.trees = trees
        self.classes = {c.qualname: c for m in modules for c in m.classes}
        self.scopes = {m.path: Scope(m, trees[m.path]) for m in modules}

    def class_of(self, dotted: str, scope: Scope) -> str | None:
        qualified = scope.qualify(dotted)
        return qualified if qualified in self.classes else None

    def annotation_classes(self, text: str, scope: Scope) -> list[tuple[str, Multiplicity]]:
        """Project classes inside an annotation with the multiplicity they appear with."""
        found: list[tuple[str, Multiplicity]] = []

        def visit(node: ast.expr, many: Multiplicity, depth: int = 0) -> None:
            if depth > 10:
                return
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                try:
                    visit(ast.parse(node.value, mode="eval").body, many, depth + 1)
                except SyntaxError:
                    return
            elif isinstance(node, ast.Name | ast.Attribute):
                target = self.class_of(ast.unparse(node), scope)
                if target:
                    found.append((target, many))
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                visit_union(_union_members(node), many, depth)
            elif isinstance(node, ast.Subscript):
                container = ast.unparse(node.value).split(".")[-1]
                items = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
                if container == "Optional":
                    visit_union([*items, ast.Constant(None)], many, depth)
                elif container == "Union":
                    visit_union(items, many, depth)
                elif container in _MAPPINGS:
                    visit(items[-1], "*", depth + 1)
                elif container == "Annotated":
                    visit(items[0], many, depth + 1)
                else:
                    for item in items:
                        visit(item, "*" if container in _MANY else many, depth + 1)

        def visit_union(members: list[ast.expr], many: Multiplicity, depth: int) -> None:
            optional = any(isinstance(m, ast.Constant) and m.value is None for m in members)
            for member in members:
                if not (isinstance(member, ast.Constant) and member.value is None):
                    visit(member, "0..1" if optional and many == "1" else many, depth + 1)

        try:
            visit(ast.parse(text, mode="eval").body, "1")
        except SyntaxError:
            return []
        return found

    def link(self) -> list[Relation]:
        inheritance: list[Relation] = []
        associations: list[Relation] = []
        dependencies: list[Relation] = []
        for module in self.modules:
            scope = self.scopes[module.path]
            for cls in module.classes:
                inheritance += self._inheritance(cls, scope)
                associations += self._associations(cls, scope)
        related = {(r.source, r.target) for r in [*inheritance, *associations]}
        for module in self.modules:
            scope = self.scopes[module.path]
            for cls in module.classes:
                dependencies += self._dependencies(cls, scope, self.trees[module.path], related)
        return [*inheritance, *associations, *dependencies]

    def _inheritance(self, cls: ClassModel, scope: Scope) -> list[Relation]:
        relations = []
        for index, base in enumerate(cls.bases):
            target = self.class_of(base, scope)
            if target:
                relations.append(
                    Relation(
                        kind="inheritance", source=cls.qualname, target=target, via=f"base {base}"
                    )
                )
                cls.bases[index] = target
        return relations

    def _associations(self, cls: ClassModel, scope: Scope) -> list[Relation]:
        return [
            Relation(
                kind="association",
                source=cls.qualname,
                target=target,
                via=f"attribute {attribute.name}: {attribute.annotation}",
                multiplicity=many,
            )
            for attribute in cls.attributes
            if attribute.annotation
            for target, many in self.annotation_classes(attribute.annotation, scope)
        ]

    def _dependencies(
        self, cls: ClassModel, scope: Scope, tree: ast.Module, related: set[tuple[str, str]]
    ) -> list[Relation]:
        candidates: list[tuple[str, str]] = []
        nodes = _method_nodes(tree, cls.name)
        for method in cls.methods:
            for param in method.params:
                if param.annotation:
                    via = f"param {param.name.lstrip('*')}: {param.annotation}"
                    candidates += [
                        (t, via) for t, _ in self.annotation_classes(param.annotation, scope)
                    ]
            if method.returns:
                via = f"returns {method.returns}"
                candidates += [(t, via) for t, _ in self.annotation_classes(method.returns, scope)]
            node = nodes.get(method.name)
            for call in ast.walk(node) if node else []:
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name | ast.Attribute):
                    target = self.class_of(ast.unparse(call.func), scope)
                    if target:
                        candidates.append((target, f"creates {ast.unparse(call.func)}()"))

        relations = []
        seen = set(related)
        for target, via in candidates:
            if target == cls.qualname or (cls.qualname, target) in seen:
                continue
            seen.add((cls.qualname, target))
            relations.append(
                Relation(kind="dependency", source=cls.qualname, target=target, via=via)
            )
        return relations


def _union_members(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return [*_union_members(node.left), *_union_members(node.right)]
    return [node]


def _method_nodes(tree: ast.Module, class_name: str) -> dict[str, FunctionNode]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {child.name: child for child in node.body if isinstance(child, FunctionNode)}
    return {}
