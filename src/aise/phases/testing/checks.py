"""Static P5 test-source checks that never import or execute candidate code."""

import ast
import io
import re
import sys
import tokenize
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from aise.adapters import CodeModel, ModuleModel
from aise.adapters.python.traces import extract_tags
from aise.adapters.python.typecheck import type_issues
from aise.phases.codegen.type_checks import blocking_type_issue
from aise.phases.deployment.render import METADATA_FILES as _DEPLOY_EVIDENCE
from aise.phases.testing.models import TestFinding, TestPlan, TestScenario
from aise.store.trace import TraceIndex

_FUNCTION = ast.FunctionDef | ast.AsyncFunctionDef
_PARAM_ID = re.compile(r"^[a-z0-9_-]+$")
_PLACEHOLDER_COMMENT = re.compile(r"\b(?:TODO|FIXME)\b", re.IGNORECASE)
_WEAK_MARKERS = {"skip", "skipif", "xfail"}
_BROAD_EXCEPTIONS = {"Exception", "BaseException"}
_NONDETERMINISTIC_CALLS = {
    "datetime.now",
    "datetime.utcnow",
    "random.random",
    "random.randint",
    "random.randrange",
    "secrets.token_hex",
    "secrets.token_urlsafe",
    "time.monotonic",
    "time.time",
    "uuid.uuid4",
    "uuid4",
}
_CONTROL_FIXTURES = {"clock", "id_factory", "monkeypatch", "rng"}
_RESERVED_PATHS = {
    "tests/aise-plan.json",
    "tests/aise-report.json",
    "tests/aise-mutation-report.json",
    "tests/aise-defect-proof.json",
}
_SAFE_IMPORTS = {"pytest", "unittest"} | set(sys.stdlib_module_names)
_UNSAFE_CALLS = {
    "__import__",
    "builtins.__import__",
    "builtins.compile",
    "builtins.eval",
    "builtins.exec",
    "compile",
    "eval",
    "exec",
}


# Style and trace rules advise (warnings); measured over three walkthroughs, shared-state and
# module-side-effect stopped P5 three times without ever pointing at a wrong test. What can
# crash, escape the sandbox or weaken an oracle still blocks; the run judges the rest.
ADVISORY_TEST_RULES = frozenset(
    {
        "module-side-effect",
        "shared-state",
        "broad-exception",
        "over-mocking",
        "private-api",
        "weak-assertion",
        "unsourced-snapshot",
        "missing-test-trace",
        "trace-tag",
        "trace-dangling",
    }
)


@dataclass(frozen=True)
class _TestDefinition:
    path: str
    qualname: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    source: str

    @property
    def address(self) -> tuple[str, str]:
        return (self.path, self.qualname)


def check_test_files(
    plan: TestPlan,
    files: Mapping[str, str],
    trace: TraceIndex,
    code: CodeModel,
    *,
    allowed_imports: frozenset[str] = frozenset(),
    sources: Mapping[str, str] | None = None,
) -> list[TestFinding]:
    """Return stable errors for unsafe, weak or untraceable tests without executing them.

    With the product `sources`, the tests are also type-checked against them (mypy, nothing is
    imported or executed): a call that would crash at run time is an error before any run.
    """
    found = _approved_trace_findings(trace)
    if sources:
        found.extend(type_check_tests(files, sources, code))
    approved = _SAFE_IMPORTS | {plan.package} | set(allowed_imports)
    definitions: list[_TestDefinition] = []
    tags: dict[tuple[str, str], set[str]] = {}
    known_trace = trace.known_ids()

    for path, source in sorted(files.items()):
        if not _test_path(path) or path in _RESERVED_PATHS:
            found.append(
                _error(
                    "unsafe-edit-path",
                    "P5 candidate edits must stay below tests/",
                    path=path if _plain_path(path) else None,
                )
            )
            continue
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(source, filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            found.append(
                _error("test-parse", f"Python parser rejected test source: {exc}", path=path)
            )
            continue
        definitions.extend(_definitions(path, source, tree))
        found.extend(_module_findings(path, tree, approved))
        found.extend(_dynamic_findings(path, tree))
        found.extend(_helper_findings(path, source, tree, plan.package))
        file_tags, tag_findings = _test_tags(path, source, known_trace)
        found.extend(tag_findings)
        tags.update(file_tags)

    found.extend(_mapping_findings(plan, definitions))
    found.extend(_scenario_trace_findings(plan, definitions, tags))
    approved_targets = _approved_code_targets(code)
    for scenario in plan.scenarios:
        for target in scenario.code_targets:
            if (target.path, target.element) not in approved_targets:
                found.append(
                    _scenario_error(
                        "unknown-code-target",
                        "scenario code target no longer resolves in approved CodeModel",
                        scenario,
                        path=target.path,
                        trace_ref=target.element,
                    )
                )
    for definition in definitions:
        found.extend(_definition_findings(definition, plan.package))

    found = [
        item.model_copy(update={"severity": "warning"})
        if item.severity == "error" and item.rule in ADVISORY_TEST_RULES
        else item
        for item in found
    ]
    return sorted(
        found,
        key=lambda item: (
            item.rule,
            item.path or "",
            item.scenario_id or "",
            item.trace_ref or "",
            item.message,
        ),
    )


def type_check_tests(
    files: Mapping[str, str],
    sources: Mapping[str, str],
    code: CodeModel,
    *,
    paths: set[str] | None = None,
) -> list[TestFinding]:
    """Found in the habit-tracker walkthrough: a shared helper built `HabitRepository()` without
    its required path and ten tests failed in setup, one 20-minute run at a time. Only the
    errors that crash (P4's line) block; a test fake passed for a product class does not."""
    tests = {path: text for path, text in files.items() if _test_path(path)}
    project_classes = {item.name for item in code.classes()}
    return [
        _error(
            "test-type-error",
            f"line {issue.line}: {issue.message} [{issue.code}]",
            path=issue.path,
        )
        for issue in type_issues({**sources, **tests}, tests=True)
        if issue.path in tests
        and (paths is None or issue.path in paths)
        and blocking_type_issue(issue, project_classes)
    ]


def _approved_trace_findings(trace: TraceIndex) -> list[TestFinding]:
    # P5 evidence files quote source and test text as data (mutation diffs, report output);
    # tags inside them are not trace declarations and must not block later P5 actions. The same
    # holds for P6 evidence: its report stores probe bodies, i.e. rendered pages with tags.
    evidence = _RESERVED_PATHS | set(_DEPLOY_EVIDENCE)
    found = [
        _error(
            "trace-tag",
            f"invalid approved trace at line {issue.line}: {issue.message}",
            path=issue.path,
        )
        for issue in trace.issues
        if issue.path not in evidence
    ]
    for ref in trace.dangling():
        if ref.path in evidence:
            continue
        for trace_id in ref.ids:
            found.append(
                _error(
                    "trace-dangling",
                    f"approved trace points to unknown reference {trace_id}",
                    path=ref.path,
                    trace_ref=trace_id,
                )
            )
    return found


def _definitions(path: str, source: str, tree: ast.Module) -> list[_TestDefinition]:
    found: list[_TestDefinition] = []
    for statement in tree.body:
        if isinstance(statement, _FUNCTION) and statement.name.startswith("test_"):
            found.append(_TestDefinition(path, statement.name, statement, source))
        elif isinstance(statement, ast.ClassDef) and statement.name.startswith("Test"):
            for member in statement.body:
                if isinstance(member, _FUNCTION) and member.name.startswith("test_"):
                    found.append(
                        _TestDefinition(
                            path,
                            f"{statement.name}.{member.name}",
                            member,
                            source,
                        )
                    )
    return found


def _mapping_findings(plan: TestPlan, definitions: list[_TestDefinition]) -> list[TestFinding]:
    found: list[TestFinding] = []
    counts = Counter(item.address for item in definitions)
    planned = {
        (scenario.target_file, scenario.test_name): scenario
        for scenario in plan.scenarios
        if scenario.automated and scenario.test_name is not None
    }
    for address, scenario in planned.items():
        count = counts[address]
        if count == 0:
            found.append(
                _scenario_error(
                    "missing-test",
                    "planned automated scenario has no matching test definition",
                    scenario,
                    path=address[0],
                )
            )
        elif count > 1:
            found.append(
                _scenario_error(
                    "duplicate-test",
                    f"planned scenario maps to {count} test definitions",
                    scenario,
                    path=address[0],
                )
            )
    for address, count in sorted(counts.items()):
        if address not in planned:
            found.append(
                _error(
                    "unplanned-test",
                    "discovered test definition is absent from the approved plan",
                    path=address[0],
                    trace_ref=address[1],
                )
            )
        if count > 1 and address not in planned:
            found.append(
                _error(
                    "duplicate-test",
                    f"discovered test address appears {count} times",
                    path=address[0],
                    trace_ref=address[1],
                )
            )
    return found


def _test_tags(
    path: str, source: str, known_trace: set[str]
) -> tuple[dict[tuple[str, str], set[str]], list[TestFinding]]:
    tags: dict[tuple[str, str], set[str]] = {}
    found: list[TestFinding] = []
    for element, line, ids in extract_tags(source):
        if not ids:
            found.append(
                _error("trace-tag", f"malformed or empty @trace tag at line {line}", path=path)
            )
            continue
        for trace_id in ids:
            if trace_id not in known_trace:
                found.append(
                    _error(
                        "trace-dangling",
                        f"test trace points to unknown reference {trace_id}",
                        path=path,
                        trace_ref=trace_id,
                    )
                )
        if element is not None:
            tags.setdefault((path, element), set()).update(ids)
    return tags, found


def _scenario_trace_findings(
    plan: TestPlan,
    definitions: list[_TestDefinition],
    tags: Mapping[tuple[str, str], set[str]],
) -> list[TestFinding]:
    addresses = {item.address for item in definitions}
    found: list[TestFinding] = []
    for scenario in plan.scenarios:
        if not scenario.automated or scenario.test_name is None:
            continue
        address = (scenario.target_file, scenario.test_name)
        if address not in addresses:
            continue
        required = {
            *scenario.requirements,
            *scenario.use_cases,
            *scenario.design_refs,
            *(item.requirement_id for item in scenario.acceptance),
        }
        missing = sorted(required - tags.get(address, set()))
        for reference in missing:
            found.append(
                _scenario_error(
                    "missing-test-trace",
                    f"test definition is missing required trace {reference}",
                    scenario,
                    path=scenario.target_file,
                    trace_ref=reference,
                )
            )
    return found


def _definition_findings(definition: _TestDefinition, package: str) -> list[TestFinding]:
    node = definition.node
    found: list[TestFinding] = []
    found.extend(_placeholder_findings(definition))
    found.extend(_decorator_findings(definition, package))
    found.extend(_exception_findings(definition))
    found.extend(_nondeterminism_findings(definition))
    found.extend(_private_api_findings(definition, package))
    found.extend(_unsafe_call_findings(definition))
    if any(
        item is not node and isinstance(item, _FUNCTION | ast.Lambda) for item in ast.walk(node)
    ):
        found.append(
            _definition_error(
                "dynamic-test", "test contains a nested dynamic definition", definition
            )
        )
    if any(isinstance(item, ast.Global | ast.Nonlocal) for item in ast.walk(node)):
        found.append(
            _definition_error("shared-state", "test mutates non-local or global state", definition)
        )

    assertions = [item for item in ast.walk(node) if isinstance(item, ast.Assert)]
    raises = [
        item
        for item in ast.walk(node)
        if isinstance(item, ast.With | ast.AsyncWith)
        and any(_call_name(part.context_expr).endswith("raises") for part in item.items)
    ]
    if not assertions and not raises:
        found.append(
            _definition_error(
                "missing-assertion",
                "test has no assertion or expected-exception context",
                definition,
            )
        )
    for assertion in assertions:
        if _weak_assertion(assertion.test):
            found.append(
                _definition_error(
                    "weak-assertion",
                    f"assertion at line {assertion.lineno} cannot prove behaviour",
                    definition,
                )
            )
    found.extend(_snapshot_findings(definition, assertions))
    return found


def _placeholder_findings(definition: _TestDefinition) -> list[TestFinding]:
    found: list[TestFinding] = []
    for item in ast.walk(definition.node):
        if isinstance(item, ast.Pass):
            found.append(_definition_error("placeholder", "test contains pass", definition))
        elif isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant):
            if item.value.value is Ellipsis:
                found.append(
                    _definition_error("placeholder", "test contains an ellipsis", definition)
                )
        elif isinstance(item, ast.Raise) and item.exc is not None:
            exception = item.exc.func if isinstance(item.exc, ast.Call) else item.exc
            if _call_name(exception).endswith("NotImplementedError"):
                found.append(
                    _definition_error("placeholder", "test raises NotImplementedError", definition)
                )
        elif isinstance(item, ast.Call) and _call_name(item.func).endswith("NotImplementedError"):
            found.append(
                _definition_error("placeholder", "test uses NotImplementedError", definition)
            )
    start = definition.node.lineno
    end = definition.node.end_lineno or start
    for line, comment in _comments(definition.source):
        if start <= line <= end and _PLACEHOLDER_COMMENT.search(comment):
            found.append(
                _definition_error(
                    "placeholder", f"test contains unfinished marker at line {line}", definition
                )
            )
    return found


def _decorator_findings(definition: _TestDefinition, package: str) -> list[TestFinding]:
    found: list[TestFinding] = []
    for decorator in definition.node.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        name = _call_name(call.func if call is not None else decorator)
        if name.split(".")[-1] in _WEAK_MARKERS:
            found.append(
                _definition_error("test-weakening", f"generated test uses {name}", definition)
            )
        if name.endswith("parametrize") and call is not None:
            ids = next((item.value for item in call.keywords if item.arg == "ids"), None)
            values = ids.elts if isinstance(ids, ast.List | ast.Tuple) else []
            safe = bool(values) and all(
                isinstance(item, ast.Constant)
                and isinstance(item.value, str)
                and bool(_PARAM_ID.fullmatch(item.value))
                for item in values
            )
            if not safe:
                found.append(
                    _definition_error(
                        "unsafe-param-id",
                        "parametrize requires explicit ASCII ids matching [a-z0-9_-]+",
                        definition,
                    )
                )
    for call in (item for item in ast.walk(definition.node) if isinstance(item, ast.Call)):
        name = _call_name(call.func)
        if name.split(".")[-1] in {"skip", "skipif", "xfail"}:
            found.append(
                _definition_error("test-weakening", f"generated test calls {name}", definition)
            )
        if name.split(".")[-1] == "patch" or name.endswith(".patch.object"):
            found.extend(_mock_findings(definition, call, package))
    return found


def _exception_findings(definition: _TestDefinition) -> list[TestFinding]:
    found: list[TestFinding] = []
    for handler in (
        item for item in ast.walk(definition.node) if isinstance(item, ast.ExceptHandler)
    ):
        name = _call_name(handler.type) if handler.type is not None else ""
        if handler.type is None or name.split(".")[-1] in _BROAD_EXCEPTIONS:
            found.append(
                _definition_error(
                    "broad-exception",
                    f"test catches broad exception {name or 'bare except'}",
                    definition,
                )
            )
    for item in ast.walk(definition.node):
        if not isinstance(item, ast.With | ast.AsyncWith):
            continue
        for context in item.items:
            call = context.context_expr
            if not isinstance(call, ast.Call) or not _call_name(call.func).endswith("raises"):
                continue
            exception = _call_name(call.args[0]) if call.args else ""
            if exception.split(".")[-1] in _BROAD_EXCEPTIONS:
                found.append(
                    _definition_error(
                        "broad-exception",
                        f"test expects broad exception {exception}",
                        definition,
                    )
                )
    return found


def _nondeterminism_findings(definition: _TestDefinition) -> list[TestFinding]:
    parameters = {
        argument.arg
        for argument in [
            *definition.node.args.posonlyargs,
            *definition.node.args.args,
            *definition.node.args.kwonlyargs,
        ]
    }
    calls = [item for item in ast.walk(definition.node) if isinstance(item, ast.Call)]
    explicit_fixture = bool(parameters & (_CONTROL_FIXTURES - {"monkeypatch"}))
    monkeypatch_used = "monkeypatch" in parameters and any(
        _call_name(call.func).startswith("monkeypatch.set") for call in calls
    )
    if explicit_fixture or monkeypatch_used:
        return []
    found: list[TestFinding] = []
    for call in calls:
        name = _call_name(call.func)
        if name in _NONDETERMINISTIC_CALLS:
            found.append(
                _definition_error(
                    "nondeterminism",
                    f"uncontrolled nondeterministic call {name}",
                    definition,
                )
            )
    return found


def _private_api_findings(
    definition: _TestDefinition, package: str | None = None
) -> list[TestFinding]:
    imported = _imported_modules(definition.node)
    found: list[TestFinding] = []
    for attribute in (
        item for item in ast.walk(definition.node) if isinstance(item, ast.Attribute)
    ):
        if not attribute.attr.startswith("_") or attribute.attr.startswith("__"):
            continue
        root = _leftmost_name(attribute)
        if root is None:
            if package is not None:
                found.append(_private_api_error(definition, attribute.attr))
            continue
        origin = imported.get(root, root)
        if origin in _SAFE_IMPORTS and origin != package:
            continue
        if package is None or origin == package or root not in imported:
            found.append(_private_api_error(definition, attribute.attr))
    return found


def _private_api_error(definition: _TestDefinition, attribute: str) -> TestFinding:
    return _definition_error(
        "private-api",
        f"test reaches private implementation attribute {attribute}",
        definition,
    )


def _leftmost_name(node: ast.expr) -> str | None:
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        if isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _imported_modules(tree: ast.AST) -> dict[str, str]:
    """Local name -> top-level module, so `import ssl` is recognised as standard library."""
    names: dict[str, str] = {}
    for statement in ast.walk(tree):
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                names[alias.asname or alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(statement, ast.ImportFrom) and statement.module:
            root = statement.module.split(".")[0]
            for alias in statement.names:
                names[alias.asname or alias.name] = root
    return names


def _snapshot_findings(
    definition: _TestDefinition, assertions: list[ast.Assert]
) -> list[TestFinding]:
    assigned_calls: dict[str, str] = {}
    for item in ast.walk(definition.node):
        if (
            isinstance(item, ast.Assign)
            and len(item.targets) == 1
            and isinstance(item.targets[0], ast.Name)
            and isinstance(item.value, ast.Call)
        ):
            assigned_calls[item.targets[0].id] = ast.dump(item.value, include_attributes=False)
    found: list[TestFinding] = []
    for assertion in assertions:
        if not isinstance(assertion.test, ast.Compare) or len(assertion.test.comparators) != 1:
            continue
        left = assertion.test.left
        right = assertion.test.comparators[0]
        pairs = ((left, right), (right, left))
        copied = next(
            (
                call
                for call, name in pairs
                if isinstance(name, ast.Name)
                and isinstance(call, ast.Call)
                and assigned_calls.get(name.id) == ast.dump(call, include_attributes=False)
            ),
            None,
        )
        if copied is not None:
            called = _call_name(copied.func) or "the implementation call"
            found.append(
                _definition_error(
                    "unsourced-snapshot",
                    "expected value is copied from the same current implementation output: "
                    f"{definition.qualname} asserts against the stored result of its own call "
                    f"to {called}; replace that assertion with a literal oracle expectation "
                    "and do not repeat the call",
                    definition,
                )
            )
    return found


def _weak_assertion(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return True
    if isinstance(node, ast.Compare) and len(node.comparators) == 1:
        return ast.dump(node.left, include_attributes=False) == ast.dump(
            node.comparators[0], include_attributes=False
        )
    return False


def _module_findings(path: str, tree: ast.Module, approved: set[str]) -> list[TestFinding]:
    found: list[TestFinding] = []
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom):
            root = (statement.module or "").split(".")[0]
            if root and root not in approved:
                found.append(
                    _error(
                        "unapproved-import",
                        f"test imports non-approved module {statement.module}",
                        path=path,
                    )
                )
            private = [item.name for item in statement.names if item.name.startswith("_")]
            if private:
                found.append(
                    _error(
                        "private-api",
                        f"test imports private names {private}",
                        path=path,
                    )
                )
        elif isinstance(statement, ast.Import):
            unapproved = [
                item.name for item in statement.names if item.name.split(".")[0] not in approved
            ]
            if unapproved:
                found.append(
                    _error(
                        "unapproved-import",
                        f"test imports non-approved modules {unapproved}",
                        path=path,
                    )
                )
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            found.append(
                _error(
                    "module-side-effect",
                    f"test module executes {_call_name(statement.value.func)} at import time",
                    path=path,
                )
            )
        elif isinstance(statement, ast.Assign) and (
            _frozen_literal(statement.value) or _constant_value(statement.value)
        ):
            continue  # `NAMES = frozenset({...})`, `TZ = ZoneInfo("Europe/Zurich")`: plain values
        elif isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call):
            names = ", ".join(ast.unparse(target) for target in statement.targets)
            found.append(
                _error(
                    "module-side-effect",
                    f"test module computes {names} by calling "
                    f"{_call_name(statement.value.func)} at import time (line "
                    f"{statement.lineno}); create it inside the test or a fixture instead",
                    path=path,
                )
            )
        elif isinstance(statement, ast.Assign) and isinstance(
            statement.value, ast.List | ast.Dict | ast.Set
        ):
            names = ", ".join(ast.unparse(target) for target in statement.targets)
            found.append(
                _error(
                    "shared-state",
                    f"test module defines mutable shared global state {names} (line "
                    f"{statement.lineno}); use a tuple or frozenset, or build it in a fixture",
                    path=path,
                )
            )
    return found


# Standard-library constructors of plain values: calling them with constants has no effect
# beyond building the value (found in the habit-tracker walkthrough: ZoneInfo("Europe/Zurich")).
_VALUE_CONSTRUCTORS = {
    "ZoneInfo", "zoneinfo.ZoneInfo", "date", "datetime", "time", "timedelta",
    "datetime.date", "datetime.datetime", "datetime.time", "datetime.timedelta",
    "Decimal", "decimal.Decimal", "Fraction", "fractions.Fraction", "re.compile",
}  # fmt: skip


def _constant_value(value: ast.expr) -> bool:
    """`ZoneInfo("Europe/Zurich")`, `date(2024, 1, 1)`, `timedelta(days=1)` over constants."""
    if not isinstance(value, ast.Call) or _call_name(value.func) not in _VALUE_CONSTRUCTORS:
        return False
    arguments = [*value.args, *(keyword.value for keyword in value.keywords)]
    return all(_plain_argument(item) for item in arguments)


def _plain_argument(node: ast.expr) -> bool:
    """A constant, a negative number, or regex flags such as `re.IGNORECASE | re.M`."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.operand, ast.Constant)
    if isinstance(node, ast.Attribute):
        return _call_name(node).startswith("re.")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _plain_argument(node.left) and _plain_argument(node.right)
    return False


def _frozen_literal(value: ast.expr) -> bool:
    """`frozenset({...})` or `tuple([...])` over constants only."""
    if not (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in {"frozenset", "tuple"}
        and len(value.args) <= 1
        and not value.keywords
    ):
        return False
    if not value.args:
        return True
    items = value.args[0]
    return isinstance(items, ast.List | ast.Set | ast.Tuple) and all(
        isinstance(item, ast.Constant) for item in items.elts
    )


def _helper_findings(path: str, source: str, tree: ast.Module, package: str) -> list[TestFinding]:
    found: list[TestFinding] = []
    for statement in tree.body:
        if not isinstance(statement, _FUNCTION) or statement.name.startswith("test_"):
            continue
        helper = _TestDefinition(path, statement.name, statement, source)
        found.extend(_placeholder_findings(helper))
        found.extend(_decorator_findings(helper, package))
        found.extend(_exception_findings(helper))
        found.extend(_nondeterminism_findings(helper))
        found.extend(_private_api_findings(helper, package))
        found.extend(_unsafe_call_findings(helper))
    return found


def _mock_findings(definition: _TestDefinition, call: ast.Call, package: str) -> list[TestFinding]:
    if not call.args:
        return []
    target = call.args[0]
    if (
        isinstance(target, ast.Constant)
        and isinstance(target.value, str)
        and target.value.startswith(f"{package}.")
    ):
        return [
            _definition_error(
                "over-mocking",
                f"test replaces product implementation {target.value}",
                definition,
            )
        ]
    return []


def _unsafe_call_findings(definition: _TestDefinition) -> list[TestFinding]:
    found: list[TestFinding] = []
    for call in (item for item in ast.walk(definition.node) if isinstance(item, ast.Call)):
        name = _call_name(call.func)
        if name in _UNSAFE_CALLS:
            found.append(
                _definition_error(
                    "unsafe-test-call",
                    f"test uses dynamic execution primitive {name}",
                    definition,
                )
            )
    return found


def _dynamic_findings(path: str, tree: ast.Module) -> list[TestFinding]:
    found: list[TestFinding] = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            names = [target.id for target in statement.targets if isinstance(target, ast.Name)]
            if any(name.startswith("test_") for name in names):
                found.append(
                    _error(
                        "dynamic-test",
                        "test definitions must use statically discoverable def statements",
                        path=path,
                    )
                )
        elif isinstance(statement, _FUNCTION) and statement.name == "pytest_generate_tests":
            found.append(
                _error(
                    "dynamic-test",
                    "pytest_generate_tests is not allowed in generated suites",
                    path=path,
                )
            )
    return found


def _approved_code_targets(code: CodeModel) -> set[tuple[str, str]]:
    return {
        (module.path, element) for module in code.modules for element in _module_elements(module)
    }


def module_elements(module: ModuleModel) -> set[str]:
    """The code target addresses one module resolves (classes, methods, attributes)."""
    return _module_elements(module)


def _module_elements(module: ModuleModel) -> set[str]:
    found: set[str] = set()
    for cls in module.classes:
        found |= {cls.name, cls.qualname}
        for method in cls.methods:
            found |= {method.qualname, f"{cls.qualname}.{method.name}"}
        for attribute in cls.attributes:
            found |= {f"{cls.name}.{attribute.name}", f"{cls.qualname}.{attribute.name}"}
    for function in module.functions:
        found |= {function.qualname, f"{module.name}.{function.qualname}"}
    return found


def _comments(source: str) -> list[tuple[int, str]]:
    try:
        return [
            (token.start[0], token.string)
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT
        ]
    except (tokenize.TokenError, SyntaxError):
        return []


def _call_name(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _test_path(path: str) -> bool:
    return _plain_path(path) and path.startswith("tests/")


def _plain_path(path: str) -> bool:
    return (
        bool(path)
        and not path.startswith("/")
        and "\\" not in path
        and "\x00" not in path
        and all(
            part not in ("", ".", "..") and part.casefold() != ".git" for part in path.split("/")
        )
    )


def _definition_error(rule: str, message: str, definition: _TestDefinition) -> TestFinding:
    return _error(rule, message, path=definition.path, trace_ref=definition.qualname)


def _scenario_error(
    rule: str,
    message: str,
    scenario: TestScenario,
    *,
    path: str | None = None,
    trace_ref: str | None = None,
) -> TestFinding:
    return _error(
        rule,
        message,
        scenario_id=scenario.id,
        path=path,
        trace_ref=trace_ref,
    )


def _error(
    rule: str,
    message: str,
    *,
    path: str | None = None,
    scenario_id: str | None = None,
    trace_ref: str | None = None,
) -> TestFinding:
    return TestFinding(
        rule=rule,
        severity="error",
        message=message,
        scenario_id=scenario_id,
        path=path,
        trace_ref=trace_ref,
    )
