"""Bounded deterministic AST mutation candidates for P5 test-strength evidence.

Candidates are derived only from approved source/test mappings. The agent applies each one to an
isolated temporary tree; this module never writes the workspace.
"""

import ast
import difflib
import hashlib
from dataclasses import dataclass
from typing import Literal

from aise.phases.testing.models import TestPlan
from aise.phases.testing.staging import fingerprint

MAX_MUTANTS = 5
Operator = Literal["negate-condition", "replace-return", "arithmetic-boundary", "remove-call"]
_OPERATORS: tuple[Operator, ...] = (
    "negate-condition",
    "replace-return",
    "arithmetic-boundary",
    "remove-call",
)


@dataclass(frozen=True)
class CandidateMutation:
    id: str
    path: str
    line: int
    operator: Operator
    original: str
    mutated: str
    nodeids: tuple[str, ...]
    unified_diff: str


class MutationError(ValueError):
    """A candidate mutation could not be created or applied safely."""


def candidate_mutations(
    plan: TestPlan,
    source: dict[str, str],
    tests: dict[str, str],
) -> list[CandidateMutation]:
    """Return at most five deterministic, mapped mutations in path/line/operator order."""
    found: list[CandidateMutation] = []
    for path in sorted(source):
        if not path.startswith("src/") or not path.endswith(".py"):
            continue
        text = source[path]
        try:
            tree = ast.parse(text, filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        qualnames = _qualnames(tree)
        seen: set[tuple[str, int]] = set()
        for operator in _OPERATORS:
            for node in ast.walk(tree):
                if (operator, getattr(node, "lineno", 0)) in seen:
                    continue
                mutated = _mutate(text, node, operator)
                if mutated is None:
                    continue
                changed, line = mutated
                if changed == text or not _parses(changed, path):
                    continue
                nodeids = _mapped_nodeids(plan, path, line, qualnames.get(line, set()))
                if not nodeids:
                    continue
                seen.add((operator, line))
                diff = "".join(
                    difflib.unified_diff(
                        text.splitlines(keepends=True),
                        changed.splitlines(keepends=True),
                        fromfile=path,
                        tofile=path,
                    )
                )
                found.append(
                    CandidateMutation(
                        id=f"MUT-{len(found) + 1}",
                        path=path,
                        line=line,
                        operator=operator,
                        original=text,
                        mutated=changed,
                        nodeids=nodeids,
                        unified_diff=diff,
                    )
                )
                if len(found) >= MAX_MUTANTS:
                    return found
    return found


def apply_mutation(source: dict[str, str], mutation: CandidateMutation) -> dict[str, str]:
    if source.get(mutation.path) != mutation.original:
        raise MutationError(f"mutation {mutation.id} no longer matches {mutation.path}")
    changed = dict(source)
    changed[mutation.path] = mutation.mutated
    return changed


def source_fingerprint(source: dict[str, str]) -> str:
    return fingerprint({path: text.encode() for path, text in source.items()})


def file_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def mutation_score(killed: int, survived: int) -> float | None:
    denominator = killed + survived
    return killed / denominator if denominator else None


def _mutate(text: str, node: ast.AST, operator: Operator) -> tuple[str, int] | None:
    if operator == "negate-condition":
        return _negate_condition(text, node)
    if operator == "replace-return":
        return _replace_return(text, node)
    if operator == "arithmetic-boundary":
        return _arithmetic_boundary(text, node)
    return _remove_call(text, node)


def _negate_condition(text: str, node: ast.AST) -> tuple[str, int] | None:
    if not isinstance(node, (ast.If, ast.While)):
        return None
    condition = _single_line_segment(text, node.test)
    if condition is None:
        return None
    replacement = f"not ({condition})"
    changed = _replace_segment(text, node.test, replacement)
    return (changed, node.lineno) if changed is not None else None


def _replace_return(text: str, node: ast.AST) -> tuple[str, int] | None:
    if not isinstance(node, ast.Return) or node.value is None:
        return None
    value = _single_line_segment(text, node.value)
    if value is None or value in {"None", "True", "False"}:
        return None
    changed = _replace_segment(text, node.value, "None")
    return (changed, node.lineno) if changed is not None else None


def _arithmetic_boundary(text: str, node: ast.AST) -> tuple[str, int] | None:
    if not isinstance(node, ast.Compare):
        return None
    segment = _single_line_segment(text, node)
    if segment is None:
        return None
    replacements = {
        ast.Lt: ("<", "<="),
        ast.LtE: ("<=", "<"),
        ast.Gt: (">", ">="),
        ast.GtE: (">=", ">"),
    }
    operands = [node.left, *node.comparators]
    for index, comparison in enumerate(node.ops):
        pair = replacements.get(type(comparison))
        if pair is None:
            continue
        old, new = pair
        # The operator token lies strictly between its two operands, so a shift (`<<`) or any
        # other text inside an operand can never be edited by mistake.
        before, after = _span(operands[index]), _span(operands[index + 1])
        if before is None or after is None:
            return None
        line = _line_bytes(text, node.lineno)
        if line is None or before[1] != node.lineno or after[0] != node.lineno:
            return None
        gap = line[before[3] : after[2]]
        token = gap.strip(b" \t()")
        if token != old.encode():
            return None
        start = before[3] + gap.index(token)
        changed = _replace_bytes(text, node.lineno, start, start + len(token), new)
        return (changed, node.lineno) if changed is not None else None
    return None


def _remove_call(text: str, node: ast.AST) -> tuple[str, int] | None:
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        return None
    segment = _single_line_segment(text, node)
    if segment is None or segment.startswith("print("):
        return None
    changed = _replace_segment(text, node, "pass")
    return (changed, node.lineno) if changed is not None else None


def _single_line_segment(text: str, node: ast.AST) -> str | None:
    span = _span(node)
    if span is None or span[0] != span[1]:
        return None
    segment = ast.get_source_segment(text, node)
    return segment if segment else None


def _replace_segment(text: str, node: ast.AST, replacement: str) -> str | None:
    span = _span(node)
    if span is None:
        return None
    line_number, _end_line, start, end = span
    return _replace_bytes(text, line_number, start, end, replacement)


def _line_bytes(text: str, line_number: int) -> bytes | None:
    lines = text.splitlines(keepends=True)
    index = line_number - 1
    if not 0 <= index < len(lines):
        return None
    return lines[index].encode("utf-8")


def _replace_bytes(
    text: str,
    line_number: int,
    start: int,
    end: int,
    replacement: str,
) -> str | None:
    """Replace one line's UTF-8 byte range; `ast` column offsets count bytes, not characters."""
    lines = text.splitlines(keepends=True)
    index = line_number - 1
    encoded = _line_bytes(text, line_number)
    if encoded is None or not 0 <= start <= end <= len(encoded.rstrip(b"\r\n")):
        return None
    try:
        lines[index] = (encoded[:start] + replacement.encode("utf-8") + encoded[end:]).decode(
            "utf-8"
        )
    except UnicodeDecodeError:  # an offset inside a multi-byte character is not a token edge
        return None
    return "".join(lines)


def _parses(text: str, path: str) -> bool:
    try:
        ast.parse(text, filename=path)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return True


def _qualnames(tree: ast.Module) -> dict[int, set[str]]:
    found: dict[int, set[str]] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}.{node.name}" if prefix else node.name
            end = node.end_lineno or node.lineno
            for line in range(node.lineno, end + 1):
                found.setdefault(line, set()).add(name)
            prefix = name
        for child in ast.iter_child_nodes(node):
            visit(child, prefix)

    visit(tree, "")
    return found


def _mapped_nodeids(
    plan: TestPlan,
    path: str,
    line: int,
    qualnames: set[str],
) -> tuple[str, ...]:
    scenarios = [
        scenario
        for scenario in plan.scenarios
        if scenario.automated
        and scenario.test_name is not None
        and any(target.path == path for target in scenario.code_targets)
    ]
    matching = [
        scenario
        for scenario in scenarios
        if any(
            target.path == path
            and (
                target.element in qualnames
                or any(
                    qualname.startswith(f"{target.element}.")
                    or target.element.startswith(f"{qualname}.")
                    for qualname in qualnames
                )
            )
            for target in scenario.code_targets
        )
    ]
    selected = matching or scenarios
    return tuple(
        sorted(
            f"{scenario.target_file}::{scenario.test_name.replace('.', '::')}"
            for scenario in selected
            if scenario.test_name is not None
        )
    )


def _span(node: ast.AST) -> tuple[int, int, int, int] | None:
    line = getattr(node, "lineno", None)
    end_line = getattr(node, "end_lineno", None)
    start = getattr(node, "col_offset", None)
    end = getattr(node, "end_col_offset", None)
    if line is None or end_line is None or start is None or end is None:
        return None
    return line, end_line, start, end
