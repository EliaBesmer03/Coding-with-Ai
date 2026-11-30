"""Only what is provably broken blocks P4; conformance and traceability rules advise.

Measured over the expenses, habit-tracker and tic-tac-toe walkthroughs: structure and trace
rules stopped a phase 13 times and found one real defect; the tests stopped 8 times and found
seven. Advisory findings stay visible (warnings) and P7 drift still sees every deviation."""

from aise.phases.codegen.advisory import ADVISORY_CODE_RULES, BLOCKING_CODE_RULES, advise
from aise.phases.codegen.models import CodeFinding


def finding(rule: str) -> CodeFinding:
    return CodeFinding(rule=rule, severity="error", message=f"{rule} found")


def test_design_conformance_and_trace_rules_only_warn() -> None:
    advised = advise([finding("sequence-call"), finding("trace-interaction")])

    assert [item.severity for item in advised] == ["warning", "warning"]
    assert advised[0].message == "sequence-call found"


def test_broken_or_unsafe_code_still_blocks() -> None:
    advised = advise([finding(rule) for rule in sorted(BLOCKING_CODE_RULES)])

    assert {item.severity for item in advised} == {"error"}


def test_the_rules_that_stopped_the_walkthroughs_without_a_defect_only_warn() -> None:
    stopped = {
        "component-import",
        "sequence-call",
        "trace-interaction",
        "placeholder",
        "class-resource",
        "unknown-design-ref",
    }

    assert stopped <= ADVISORY_CODE_RULES
    assert not ADVISORY_CODE_RULES & BLOCKING_CODE_RULES
