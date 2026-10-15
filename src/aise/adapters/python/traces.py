"""`# @trace -> IDs` comments → (element, line, ids) for artifact-store's TraceExtractor.

Comments are found with `tokenize` (so tags inside strings never count); definitions with
`ast`. A tag belongs to the definition on its own line (trailing comment) or to the next
definition when only blank lines, comments and decorators lie in between; otherwise it is
module-level (element None).
"""

import ast
import io
import tokenize
from dataclasses import dataclass

TAG = "@trace"


@dataclass(frozen=True)
class _Definition:
    qualname: str
    first_line: int  # first decorator, or the def/class line
    def_line: int


def extract_tags(text: str) -> list[tuple[str | None, int, list[str]]]:
    comments = _trace_comments(text)
    if comments is None:
        return []
    definitions = _definitions(text)
    lines = text.splitlines()
    tags = []
    for line, comment, trailing in comments:
        element = _owner(line, trailing, definitions, lines)
        tags.append((element, line, _ids(comment)))
    return tags


def _trace_comments(text: str) -> list[tuple[int, str, bool]] | None:
    """(line, comment, is_trailing) for every comment containing @trace; None if untokenizable."""
    found = []
    code_lines: set[int] = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                if TAG in token.string:
                    found.append((token.start[0], token.string, token.start[0] in code_lines))
            elif token.type not in (
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.INDENT,
                tokenize.DEDENT,
            ):
                code_lines.add(token.start[0])
    except (tokenize.TokenError, SyntaxError):
        return None
    return found


def _definitions(text: str) -> list[_Definition]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    found: list[_Definition] = []

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                qualname = f"{prefix}{node.name}"
                found.append(_Definition(qualname, first, node.lineno))
                if isinstance(node, ast.ClassDef):
                    visit(node.body, f"{qualname}.")

    visit(tree.body, "")
    return found


def _owner(
    line: int, trailing: bool, definitions: list[_Definition], lines: list[str]
) -> str | None:
    if trailing:
        return next((d.qualname for d in definitions if d.def_line == line), None)
    following = sorted((d for d in definitions if d.first_line > line), key=lambda d: d.first_line)
    if not following:
        return None
    candidate = following[0]
    between = lines[line : candidate.first_line - 1]
    if all(not text.strip() or text.strip().startswith("#") for text in between):
        return candidate.qualname
    return None


def _ids(comment: str) -> list[str]:
    _, arrow, after = comment.partition(TAG)[2].partition("->")
    if not arrow:
        return []
    return [part.strip() for part in after.split(",") if part.strip()]
