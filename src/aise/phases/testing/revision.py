"""Pure hash-safe application and validation of P5 test revisions."""

import ast
import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from aise.phases.codegen import AddFile, DeleteFile, FileEdit, ReplaceFile
from aise.phases.testing.models import ManagedTestFile, TestPlan, TestScenario

Preview = tuple[str, str, str]
_RESERVED = {
    "tests/aise-plan.json",
    "tests/aise-report.json",
    "tests/aise-mutation-report.json",
    "tests/aise-defect-proof.json",
}


class TestEditConflictError(ValueError):
    """A proposed test edit is unsafe, stale or internally inconsistent."""


@dataclass(frozen=True)
class AppliedTests:
    files: dict[str, str]
    changed_paths: list[str]
    previews: list[Preview]


def apply_test_edits(files: Mapping[str, str], edits: list[FileEdit]) -> AppliedTests:
    """Validate every full-file edit before returning an in-memory candidate suite."""

    counts = Counter(edit.path for edit in edits)
    duplicate = next((path for path, count in sorted(counts.items()) if count > 1), None)
    if duplicate is not None:
        raise TestEditConflictError(f"test path {duplicate!r} is edited more than once")
    ordered = sorted(edits, key=lambda item: item.path)
    for edit in ordered:
        _validate_path(edit.path)
        _validate_edit(files, edit)

    changed = dict(files)
    previews: list[Preview] = []
    for edit in ordered:
        before = files.get(edit.path)
        if isinstance(edit, AddFile):
            if before is None:
                changed[edit.path] = edit.content
                previews.append((edit.path, "", edit.content))
        elif isinstance(edit, ReplaceFile):
            assert before is not None
            if before != edit.content:
                changed[edit.path] = edit.content
                previews.append((edit.path, before, edit.content))
        else:
            assert isinstance(edit, DeleteFile)
            if before is not None:
                changed.pop(edit.path)
                previews.append((edit.path, before, ""))
    return AppliedTests(
        files=changed,
        changed_paths=[path for path, _, _ in previews],
        previews=previews,
    )


def refreshed_plan(
    plan: TestPlan,
    files: Mapping[str, str],
    added: Sequence[TestScenario] = (),
) -> TestPlan:
    """Refresh exact managed hashes, preserving adoption provenance, and add new scenarios.

    Added scenarios receive the next stable `TST-<n>` identifiers in their given order, and the
    plan keeps its deterministic level/file/id order; their oracles and traces are checked by
    `check_test_plan` like any planned scenario.
    """

    current = {item.path: item for item in plan.managed_files}
    managed = []
    for path, content in sorted(files.items()):
        existing = current.get(path)
        managed.append(
            ManagedTestFile(
                path=path,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                origin=existing.origin if existing is not None else "generated",
                adoption_approval=(existing.adoption_approval if existing is not None else None),
            )
        )
    if not added:
        return plan.model_copy(update={"managed_files": managed})
    numbers = [_scenario_number(item.id) for item in plan.scenarios]
    start = max(numbers, default=0) + 1
    new = [
        scenario.model_copy(update={"id": f"TST-{start + offset}"})
        for offset, scenario in enumerate(added)
    ]
    levels = {"unit": 0, "integration": 1, "system": 2, "acceptance": 3}
    scenarios = sorted(
        [*plan.scenarios, *new],
        key=lambda item: (levels[item.level], item.target_file, _scenario_number(item.id)),
    )
    return TestPlan.model_validate(
        {
            **plan.model_dump(),
            "scenarios": [item.model_dump() for item in scenarios],
            "managed_files": [item.model_dump() for item in managed],
        }
    )


def _scenario_number(value: str) -> int:
    prefix, _, number = value.partition("-")
    return int(number) if prefix == "TST" and number.isdigit() else 0


def predicted_nodeids(plan: TestPlan, changed_paths: list[str]) -> list[str]:
    """Conservatively select every planned test that a changed test file can affect."""

    automated = [
        f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"
        for scenario in plan.scenarios
        if scenario.automated and scenario.test_name is not None
    ]
    target_paths = {scenario.target_file for scenario in plan.scenarios}
    if any(path not in target_paths for path in changed_paths):
        return sorted(automated)
    changed = set(changed_paths)
    direct = sorted(
        f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"
        for scenario in plan.scenarios
        if scenario.automated and scenario.test_name is not None and scenario.target_file in changed
    )
    return direct or sorted(automated)


def weakened_oracles(
    before: Mapping[str, str],
    after: Mapping[str, str],
    nodeids: list[str],
) -> list[str]:
    """Return revised tests whose observable oracle count was reduced."""

    weakened = []
    for nodeid in nodeids:
        path, _, qualname = nodeid.partition("::")
        if not qualname:
            continue
        before_count = _oracle_count(before.get(path), qualname)
        after_count = _oracle_count(after.get(path), qualname)
        if before_count is not None and (after_count is None or after_count < before_count):
            weakened.append(nodeid)
    return weakened


def restore_weakened_tests(
    before: Mapping[str, str],
    after: Mapping[str, str],
    nodeids: list[str],
) -> tuple[dict[str, str], list[str]]:
    """Put every weakened test back as it was and keep the rest of the revision.

    Found in the group-chat e2e run (P7): to fix one red test the editor rewrote the whole file
    and dropped an assertion from another, green test in it; refusing the whole revision sent
    it round three times, each time over a different test. A test is restored as a unit (its
    whole definition), so no oracle ever gets weaker. Returns the files and the restored ids.
    """
    files = dict(after)
    restored = []
    for nodeid in weakened_oracles(before, files, nodeids):
        path, _, qualname = nodeid.partition("::")
        original = _definition_lines(before[path], qualname)
        if original is None:
            continue
        lines = files.get(path, "").splitlines(keepends=True)
        current = _definition_range(files.get(path, ""), qualname)
        if current is None:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines += ["\n", "\n", *original]
        else:
            start, end = current
            lines[start:end] = original
        files[path] = _with_missing_imports(before[path], "".join(lines))
        restored.append(nodeid)
    return files, restored


def _with_missing_imports(original: str, source: str) -> str:
    """Re-add the original top-level imports whose names the file uses but no longer binds
    (group-chat e2e run: `import httpx` was removed together with the weakened assertion)."""
    try:
        before, after = ast.parse(original), ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return source
    bound = {name for statement in after.body for name in _bound_names(statement)}
    used = {node.id for node in ast.walk(after) if isinstance(node, ast.Name)}
    original_lines = original.splitlines(keepends=True)
    missing = [
        "".join(original_lines[statement.lineno - 1 : statement.end_lineno])
        for statement in before.body
        if isinstance(statement, (ast.Import, ast.ImportFrom))
        and statement.end_lineno is not None
        and any(name in used and name not in bound for name in _bound_names(statement))
    ]
    if not missing:
        return source
    lines = source.splitlines(keepends=True)
    imports = [s for s in after.body if isinstance(s, (ast.Import, ast.ImportFrom))]
    future = [s for s in imports if isinstance(s, ast.ImportFrom) and s.module == "__future__"]
    docstring = (
        after.body[:1]
        if after.body
        and isinstance(after.body[0], ast.Expr)
        and isinstance(after.body[0].value, ast.Constant)
        and isinstance(after.body[0].value.value, str)
        else []
    )
    anchor = (future or docstring)[-1:]
    at = (anchor[0].end_lineno or 0) if anchor else 0
    added = [line if line.endswith("\n") else line + "\n" for line in missing]
    return "".join(lines[:at] + added + lines[at:])


def _bound_names(statement: ast.stmt) -> list[str]:
    if isinstance(statement, (ast.Import, ast.ImportFrom)):
        return [
            alias.asname or alias.name.split(".", 1)[0]
            for alias in statement.names
            if alias.name != "*"
        ]
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [statement.name]
    if isinstance(statement, (ast.Assign, ast.AnnAssign)):
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        return [
            node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name)
        ]
    return []


def _definition_range(source: str, qualname: str) -> tuple[int, int] | None:
    """0-based line slice of a test definition, decorators included."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    target = _definition(tree, qualname.split("::"))
    if target is None or target.end_lineno is None:
        return None
    first = min([target.lineno, *(item.lineno for item in target.decorator_list)])
    return first - 1, target.end_lineno


def _definition_lines(source: str, qualname: str) -> list[str] | None:
    found = _definition_range(source, qualname)
    if found is None:
        return None
    lines = source.splitlines(keepends=True)[found[0] : found[1]]
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def revision_input_sha256(plan: TestPlan, files: Mapping[str, str]) -> str:
    """Bind a proposal to the exact approved inputs, plan and current test bytes."""

    payload = {
        "inputs": plan.inputs.model_dump(mode="json"),
        "plan": plan.model_dump(mode="json"),
        "tests": {
            path: hashlib.sha256(content.encode()).hexdigest()
            for path, content in sorted(files.items())
        },
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _validate_path(path: str) -> None:
    if not path.startswith("tests/") or path in _RESERVED:
        raise TestEditConflictError(f"path {path!r} is outside test revision scope")


def _validate_edit(files: Mapping[str, str], edit: FileEdit) -> None:
    current = files.get(edit.path)
    if isinstance(edit, AddFile):
        if current is not None:
            raise TestEditConflictError(f"{edit.path} already exists")
        return
    if current is None:
        raise TestEditConflictError(f"{edit.path} is missing")
    actual = hashlib.sha256(current.encode()).hexdigest()
    if actual != edit.expected_sha256:
        raise TestEditConflictError(
            f"{edit.path} has a hash conflict: expected {edit.expected_sha256}, found {actual}"
        )


def _oracle_count(source: str | None, qualname: str) -> int | None:
    if source is None:
        return None
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    target = _definition(tree, qualname.split("::"))
    if target is None:
        return None
    assertions = sum(isinstance(node, ast.Assert) for node in ast.walk(target))
    raises = sum(
        isinstance(node, ast.With)
        and any(_is_pytest_raises(item.context_expr) for item in node.items)
        for node in ast.walk(target)
    )
    return assertions + raises


def _definition(
    tree: ast.Module | ast.ClassDef,
    parts: list[str],
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    if not parts:
        return None
    name = parts[0]
    for statement in tree.body:
        if (
            len(parts) == 1
            and isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
            and statement.name == name
        ):
            return statement
        if len(parts) > 1 and isinstance(statement, ast.ClassDef) and statement.name == name:
            return _definition(statement, parts[1:])
    return None


def _is_pytest_raises(expression: ast.expr) -> bool:
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Attribute)
        and isinstance(expression.func.value, ast.Name)
        and expression.func.value.id == "pytest"
        and expression.func.attr == "raises"
    )
