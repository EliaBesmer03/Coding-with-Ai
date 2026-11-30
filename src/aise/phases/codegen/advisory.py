"""Which P4 findings block and which only advise.

Measured over the expenses, habit-tracker and tic-tac-toe walkthroughs (git history of
.aise/workflow.json): structure and trace rules stopped a phase 13 times and found one real
defect; the tests stopped 8 times and found seven, and mypy would have reported three of those
in P4 in under a second. So P4 blocks only what is provably broken or unsafe; design
conformance and traceability are advice: shown as warnings, repaired on request, completed
automatically where aise can (trace ids). P7 drift detection reads the checks directly and
still sees every deviation between design and code.
"""

from collections.abc import Iterable

from aise.phases.codegen.models import CodeFinding

# broken, unsafe, or a plan generation cannot follow at all
BLOCKING_CODE_RULES = frozenset(
    {
        "parse-error",
        "type-error",
        "unsafe-dynamic-execution",
        "unsafe-dynamic-import",
        "unsafe-shell",
        "embedded-secret",
        "missing-planned-file",
        "external-boundary",
        "component-cycle",
        "duplicate-path",
        "path-outside-package",
        "phase-owned-file",
        "missing-package-init",
        "invalid-entrypoint",
        "generation-order",
    }
)

# the code or plan deviates from the design, or a trace is incomplete: visible, not fatal
ADVISORY_CODE_RULES = frozenset(
    {
        # code follows the design
        "sequence-call",
        "component-import",
        "relation-missing",
        "class-missing",
        "class-component",
        "class-external",
        "operation-missing",
        "operation-signature",
        "operation-visibility",
        "operation-duplicate",
        "attribute-missing",
        "attribute-type",
        "attribute-visibility",
        "attribute-duplicate",
        "duplicate-design-class",
        "stereotype-mismatch",
        "missing-annotation",
        "async-target",
        "dynamic-call",
        "wildcard-import",
        "unplanned-source",
        "placeholder",
        # traceability
        "trace-class",
        "trace-coverage",
        "trace-dangling",
        "trace-interaction",
        "trace-tag",
        # code plan
        "class-resource",
        "class-coverage",
        "unknown-design-ref",
        "unknown-requirement",
        "unknown-use-case",
        "dependency-justification",
        "component-dependencies",
        "file-component",
    }
)


def advise(findings: Iterable[CodeFinding]) -> list[CodeFinding]:
    """The findings with every advisory error turned into a warning (nothing is dropped)."""
    return [
        item.model_copy(update={"severity": "warning"})
        if item.severity == "error" and item.rule in ADVISORY_CODE_RULES
        else item
        for item in findings
    ]


def blocking(findings: Iterable[CodeFinding]) -> list[CodeFinding]:
    """Only the findings that still stop the phase."""
    return [item for item in advise(findings) if item.severity == "error"]
