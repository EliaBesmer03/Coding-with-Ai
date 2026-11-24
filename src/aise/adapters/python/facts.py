"""Deployment facts read from Python source with `ast` only (nothing is imported or executed).

P6 uses them as evidence, never as topology: which environment variables the code reads, which
literal GET routes exist (for smoke probes) and which absolute paths appear as string literals
(to prove that a data volume is mounted where the code writes).
"""

import ast
import re
from collections.abc import Mapping

from aise.adapters.base import DeploymentFacts, EnvRead, HttpRoute

_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_ROUTE = re.compile(r"^/[A-Za-z0-9._~/{}:-]{0,200}$")
_ABS_PATH = re.compile(r"^/[A-Za-z0-9._/-]{1,255}$")
_SQLITE_URL = re.compile(r"^sqlite:///(?P<path>/[A-Za-z0-9._/-]{1,255})$")
_ROUTE_METHODS = {"get", "route", "api_route"}


def deployment_facts(files: Mapping[str, str]) -> DeploymentFacts:
    env: list[EnvRead] = []
    routes: list[HttpRoute] = []
    paths: set[str] = set()
    for path, text in sorted(files.items()):
        if not (path.startswith("src/") and path.endswith(".py")):
            continue
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            continue  # P4 owns syntax errors
        constants = _module_constants(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                read = _env_read(node, path, constants)
                if read is not None:
                    env.append(read)
                route = _route(node, path)
                if route is not None:
                    routes.append(route)
            elif isinstance(node, ast.Subscript):
                read = _env_subscript(node, path, constants)
                if read is not None:
                    env.append(read)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                literal = _absolute_path(node.value)
                if literal is not None:
                    paths.add(literal)
    unique_routes = {(route.path, route.file, route.line): route for route in routes}
    return DeploymentFacts(
        env_reads=sorted(env, key=lambda item: (item.name, item.path, item.line)),
        get_routes=sorted(unique_routes.values(), key=lambda r: (r.path, r.file, r.line)),
        path_literals=sorted(paths),
    )


def _module_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level `NAME = "text"` / `NAME: str = "text"`; resolves `os.getenv(_DB_PATH_ENV)`."""
    constants: dict[str, str] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        else:
            continue
        text = _str_value(value)
        if isinstance(target, ast.Name) and text is not None:
            constants[target.id] = text
    return constants


def _resolved(node: ast.AST | None, constants: Mapping[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    return _str_value(node)


def _env_read(node: ast.Call, path: str, constants: Mapping[str, str]) -> EnvRead | None:
    """`os.environ.get("X", d)`, `os.getenv("X", d)`, `environ.get(...)`, `getenv(...)`."""
    function = _dotted(node.func)
    if function not in {"os.environ.get", "environ.get", "os.getenv", "getenv"}:
        return None
    name = _resolved(node.args[0], constants) if node.args else None
    if name is None or not _ENV_NAME.fullmatch(name):
        return None
    default_node = node.args[1] if len(node.args) > 1 else _keyword(node, "default")
    default = _resolved(default_node, constants) if isinstance(default_node, ast.Name) else None
    default = default if default is not None else _literal_text(default_node)
    return EnvRead(name=name, path=path, line=node.lineno, default=default, required=False)


def _env_subscript(node: ast.Subscript, path: str, constants: Mapping[str, str]) -> EnvRead | None:
    """`os.environ["X"]` (a required read: KeyError when unset)."""
    if _dotted(node.value) not in {"os.environ", "environ"}:
        return None
    name = _resolved(node.slice, constants) if isinstance(node.ctx, ast.Load) else None
    if name is None or not _ENV_NAME.fullmatch(name):
        return None
    return EnvRead(name=name, path=path, line=node.lineno, default=None, required=True)


def _route(node: ast.Call, path: str) -> HttpRoute | None:
    """`@app.get("/x")`, `@router.get("/x")`, `@app.route("/x")` (GET unless methods exclude it)."""
    if not isinstance(node.func, ast.Attribute) or node.func.attr not in _ROUTE_METHODS:
        return None
    route = _str_value(node.args[0]) if node.args else None
    if route is None or not _ROUTE.fullmatch(route) or "{" in route or "<" in route:
        return None  # parametrised routes cannot be probed without data
    if node.func.attr != "get":
        methods = _keyword(node, "methods")
        if methods is not None:
            names = _string_items(methods)
            if names is None or "GET" not in {name.upper() for name in names}:
                return None
    return HttpRoute(path=route, file=path, line=node.lineno)


def _absolute_path(value: str) -> str | None:
    sqlite = _SQLITE_URL.fullmatch(value)
    if sqlite:
        return sqlite["path"]
    if _ABS_PATH.fullmatch(value) and value.count("/") >= 1 and value != "/":
        return value
    return None


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((item.value for item in node.keywords if item.arg == name), None)


def _str_value(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _literal_text(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool)):
        return str(node.value)
    return None


def _string_items(node: ast.AST) -> list[str] | None:
    if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return None
    items = []
    for element in node.elts:
        value = _str_value(element)
        if value is None:
            return None
        items.append(value)
    return items
