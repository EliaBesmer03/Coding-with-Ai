"""Cross-module resolution: names → project qualnames, and the relations between classes."""

import ast
from typing import Literal

from aise.adapters.codemodel import Call, ClassModel, Function, ModuleModel, Relation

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
        # fully qualified callable → (definition, path of its module, owning class or None)
        self.callables: dict[str, tuple[Function, str, ClassModel | None]] = {}
        for module in modules:
            for function in module.functions:
                self.callables[f"{module.name}.{function.name}"] = (function, module.path, None)
            for cls in module.classes:
                for method in cls.methods:
                    self.callables[f"{cls.qualname}.{method.name}"] = (method, module.path, cls)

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

    def scope_of(self, cls: ClassModel) -> Scope:
        return next(self.scopes[m.path] for m in self.modules if m.name == cls.module)

    def resolve_calls(self) -> None:
        for module in self.modules:
            tree = self.trees[module.path]
            top_level = {n.name: n for n in tree.body if isinstance(n, FunctionNode)}
            for function in module.functions:
                resolver = _CallResolver(self, module.path, function, None)
                function.calls = resolver.resolve(top_level[function.name])
            for cls in module.classes:
                nodes = _method_nodes(tree, cls.name)
                for method in cls.methods:
                    resolver = _CallResolver(self, module.path, method, cls)
                    method.calls = resolver.resolve(nodes[method.name])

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


class _CallResolver:
    """Resolves the calls inside one function body (see SPEC-python-adapter.md, best effort)."""

    def __init__(
        self, linker: Linker, path: str, function: Function, owner: ClassModel | None
    ) -> None:
        self.linker = linker
        self.scope = linker.scopes[path]
        self.types: dict[str, str] = {}  # local name → project class qualname
        for param in function.params:
            if param.annotation and not param.name.startswith("*"):
                self._bind(param.name, self._single_class(param.annotation, self.scope))
        self.owner = owner

    def resolve(self, node: FunctionNode) -> list[Call]:
        is_static = any(ast.unparse(d) == "staticmethod" for d in node.decorator_list)
        if self.owner is not None and node.args.args and not is_static:
            self.types[node.args.args[0].arg] = self.owner.qualname  # self / cls
        calls = []
        ordered = sorted(
            (n for n in ast.walk(node) if isinstance(n, ast.Call | ast.Assign | ast.AnnAssign)),
            key=lambda n: (n.lineno, n.col_offset, -(n.end_col_offset or 0)),
        )
        for item in ordered:
            if isinstance(item, ast.Call):
                expression = ast.unparse(item)
                calls.append(
                    Call(
                        expression=expression[:200], target=self.target(item.func), line=item.lineno
                    )
                )
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                self._bind(
                    item.target.id, self._single_class(ast.unparse(item.annotation), self.scope)
                )
            elif isinstance(item, ast.Assign) and len(item.targets) == 1:
                target = item.targets[0]
                if isinstance(target, ast.Name):
                    self._bind(target.id, self.type_of(item.value))
        return calls

    def target(self, func: ast.expr) -> str | None:
        if isinstance(func, ast.Name):
            if func.id in self.types:
                return None  # calling a variable
            return self._callable(self.scope.qualify(func.id))
        if isinstance(func, ast.Attribute):
            owner = self.type_of(func.value)
            if owner:
                return self._method(owner, func.attr)
            return self._callable(self.scope.qualify(ast.unparse(func)))
        return None

    def type_of(self, node: ast.expr) -> str | None:
        """Project class an expression evaluates to (or refers to, for `Cls.method()`)."""
        if isinstance(node, ast.Name):
            if node.id in self.types:
                return self.types[node.id]
            return self.linker.class_of(node.id, self.scope)
        if isinstance(node, ast.Attribute):
            owner = self.type_of(node.value)
            if owner:
                return self._attribute_type(owner, node.attr)
            return self.linker.class_of(ast.unparse(node), self.scope)
        if isinstance(node, ast.Call):
            return self._return_type(self.target(node.func))
        return None

    def _callable(self, qualified: str | None) -> str | None:
        if qualified is None:
            return None
        if qualified in self.linker.classes:
            return f"{qualified}.__init__"
        return qualified if qualified in self.linker.callables else None

    def _method(self, class_qualname: str, name: str) -> str | None:
        cls = self.linker.classes.get(class_qualname)
        if cls is None:
            return None
        if any(m.name == name for m in cls.methods):
            return f"{class_qualname}.{name}"
        for base in cls.bases:
            found = self._method(base, name)
            if found:
                return found
        return None

    def _attribute_type(self, class_qualname: str, name: str) -> str | None:
        cls = self.linker.classes.get(class_qualname)
        if cls is None:
            return None
        for attribute in cls.attributes:
            if attribute.name == name and attribute.annotation:
                return self._single_class(attribute.annotation, self.linker.scope_of(cls))
        for base in cls.bases:
            found = self._attribute_type(base, name)
            if found:
                return found
        return None

    def _return_type(self, target: str | None) -> str | None:
        if target is None:
            return None
        if target.endswith(".__init__"):
            return target.removesuffix(".__init__")
        function, path, _ = self.linker.callables[target]
        if not function.returns:
            return None
        return self._single_class(function.returns, self.linker.scopes[path])

    def _single_class(self, annotation: str, scope: Scope) -> str | None:
        """The class an annotation names when it is one object (T, T | None), not a collection."""
        found = self.linker.annotation_classes(annotation, scope)
        singles = [target for target, many in found if many in ("1", "0..1")]
        return singles[0] if len(singles) == 1 else None

    def _bind(self, name: str, class_qualname: str | None) -> None:
        if class_qualname:
            self.types[name] = class_qualname
        else:
            self.types.pop(name, None)
