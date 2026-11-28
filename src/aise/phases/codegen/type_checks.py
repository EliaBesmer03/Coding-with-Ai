"""P4 type findings: mypy errors that crash at run time block; the rest are visible warnings.

The line is drawn on purpose (lesson of the walkthroughs: every over-strict rule stopped a whole
phase). Blocking: a missing attribute or name, a call with wrong arguments, assigning a
read-only property, and passing one project class where another is expected (swapped
arguments). Everything else (for example os.environ where a dict is annotated) only warns.
"""

import re
from collections.abc import Mapping

from aise.adapters import CodeModel
from aise.adapters.python.typecheck import TypeIssue, type_issues
from aise.phases.codegen.models import CodeFinding

_ALWAYS_BLOCKING = {"attr-defined", "name-defined", "call-arg"}
_INCOMPATIBLE = re.compile(r'incompatible type "(?P<given>[^"]+)"; expected "(?P<expected>[^"]+)"')
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def type_findings(files: Mapping[str, str], model: CodeModel) -> list[CodeFinding]:
    project_classes = {item.name for item in model.classes()}
    found = []
    for issue in type_issues(files):
        blocking = blocking_type_issue(issue, project_classes)
        found.append(
            CodeFinding(
                rule="type-error" if blocking else "type-warning",
                severity="error" if blocking else "warning",
                message=f"line {issue.line}: {issue.message} [{issue.code}]",
                path=issue.path,
                element=f"line {issue.line}",
            )
        )
    return found


def blocking_type_issue(issue: TypeIssue, project_classes: set[str]) -> bool:
    """True for a mypy error that crashes at run time (the line drawn above)."""
    if issue.code in _ALWAYS_BLOCKING:
        return True
    if issue.code == "misc" and "is read-only" in issue.message:
        return True
    if issue.code == "arg-type":
        match = _INCOMPATIBLE.search(issue.message)
        if match is None:
            return False
        given = set(_NAME.findall(match["given"])) & project_classes
        expected = set(_NAME.findall(match["expected"])) & project_classes
        # one project class passed where a different one is expected: swapped or wrong object
        return bool(given and expected and given.isdisjoint(expected))
    return False
