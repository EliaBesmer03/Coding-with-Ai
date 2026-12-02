"""Deterministic P5 inventory and validation of trusted test plans."""

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from aise.adapters import CodeModel, ModuleModel
from aise.phases.codegen import CodePlan
from aise.phases.design.model import DesignModel
from aise.phases.testing.models import (
    ArtifactOracleSource,
    DeveloperOracleSource,
    InputFingerprints,
    TestFinding,
    TestPlan,
    TestScenario,
)
from aise.phases.testing.staging import canonical_sha256
from aise.store import Author
from aise.store.requirements import RequirementsDoc
from aise.workflow import ConversationEntry

_SCENARIO_ID = re.compile(r"^TST-[1-9][0-9]*$")
_TEST_NAME = re.compile(r"^test_[a-z0-9_]+$")
_RESERVED = {
    "tests/aise-plan.json",
    "tests/aise-report.json",
    "tests/aise-mutation-report.json",
    "tests/aise-defect-proof.json",
}


@dataclass(frozen=True)
class TestInventory:
    """Stable approved identifiers available to the test planner."""

    functional_requirements: tuple[str, ...]
    acceptance: tuple[str, ...]
    use_cases: tuple[str, ...]
    sequences: tuple[str, ...]
    design_refs: tuple[str, ...]
    code_targets: tuple[tuple[str, str], ...]


def build_inventory(
    requirements: RequirementsDoc,
    design: DesignModel,
    code_plan: CodePlan,
    code: CodeModel,
) -> TestInventory:
    """Return independently derived, deterministic references for planning and checking."""
    planned_paths = {file.path for unit in code_plan.units for file in unit.files}
    code_targets = {
        (module.path, element)
        for module in code.modules
        if module.path in planned_paths
        for element in _module_elements(module)
        if not _private_name(element.rsplit(".", 1)[-1])
    }
    return TestInventory(
        functional_requirements=tuple(
            sorted(item.id for item in requirements.requirements if item.type == "functional")
        ),
        acceptance=tuple(
            sorted(
                _acceptance_key(item.id, index)
                for item in requirements.requirements
                for index in range(1, len(item.acceptance) + 1)
            )
        ),
        use_cases=tuple(sorted(item.id for item in design.use_cases)),
        sequences=tuple(sorted(f"sequence:{item.name}" for item in design.sequences)),
        design_refs=tuple(sorted(_design_refs(design))),
        code_targets=tuple(sorted(code_targets)),
    )


def check_test_plan(
    plan: TestPlan,
    requirements: RequirementsDoc,
    design: DesignModel,
    code_plan: CodePlan,
    code: CodeModel,
    expected: InputFingerprints,
    conversation: Sequence[ConversationEntry],
    developer: Author,
    managed_files: Mapping[str, bytes],
) -> list[TestFinding]:
    """Validate a plan only against independently supplied approved inputs and exact bytes."""
    inventory = build_inventory(requirements, design, code_plan, code)
    requirement_ids = {item.id for item in requirements.requirements}
    acceptance_ids = set(inventory.acceptance)
    use_case_ids = set(inventory.use_cases)
    design_refs = set(inventory.design_refs)
    code_targets = set(inventory.code_targets)
    planned_source = {file.path for unit in code_plan.units for file in unit.files}

    found = [
        *_check_plan_identity(plan, code_plan, expected),
        *_check_order(plan),
        *_check_scenarios(
            plan,
            requirement_ids,
            acceptance_ids,
            use_case_ids,
            design_refs,
            code_targets,
            planned_source,
            conversation,
            developer,
        ),
        *_check_coverage(plan, inventory),
        *_check_managed_files(plan, managed_files),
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


def _check_plan_identity(
    plan: TestPlan, code_plan: CodePlan, expected: InputFingerprints
) -> list[TestFinding]:
    found: list[TestFinding] = []
    if plan.package != code_plan.package:
        found.append(
            _error(
                "package-mismatch",
                f"test package {plan.package} does not match approved code package "
                f"{code_plan.package}",
            )
        )
    for field in type(expected).model_fields:
        if getattr(plan.inputs, field) != getattr(expected, field):
            found.append(
                _error(
                    "input-fingerprint",
                    f"plan {field} does not match the independently computed approved input",
                    trace_ref=field,
                )
            )
    if plan.line_coverage_target < 0.80:
        found.append(_error("coverage-target", "line coverage target must remain at least 0.80"))
    if plan.branch_coverage_target < 0.70:
        found.append(_error("coverage-target", "branch coverage target must remain at least 0.70"))
    return found


def _check_scenarios(
    plan: TestPlan,
    requirement_ids: set[str],
    acceptance_ids: set[str],
    use_case_ids: set[str],
    design_refs: set[str],
    code_targets: set[tuple[str, str]],
    planned_source: set[str],
    conversation: Sequence[ConversationEntry],
    developer: Author,
) -> list[TestFinding]:
    found: list[TestFinding] = []
    id_counts = Counter(item.id for item in plan.scenarios)
    addresses: Counter[tuple[str, str | None]] = Counter(
        (item.target_file, item.test_name)
        for item in plan.scenarios
        if item.automated and item.test_name is not None
    )
    managed_paths = {item.path for item in plan.managed_files}

    for scenario in plan.scenarios:
        if not _safe_test_path(scenario.target_file):
            found.append(
                _scenario_error(
                    "unsafe-test-path",
                    "scenario target must be a safe path below tests/",
                    scenario,
                    path=scenario.target_file,
                )
            )
        if not _SCENARIO_ID.fullmatch(scenario.id):
            found.append(
                _scenario_error(
                    "invalid-scenario-id", "scenario id must match TST-<number>", scenario
                )
            )
        if id_counts[scenario.id] > 1:
            found.append(
                _scenario_error("duplicate-scenario-id", "scenario id is not unique", scenario)
            )
        if scenario.target_file in _RESERVED:
            found.append(
                _scenario_error(
                    "reserved-test-path",
                    "reserved P5 metadata cannot be used as scenario source",
                    scenario,
                    path=scenario.target_file,
                )
            )
        if scenario.target_file not in managed_paths:
            found.append(
                _scenario_error(
                    "unmanaged-target",
                    "scenario target is absent from managed_files",
                    scenario,
                    path=scenario.target_file,
                )
            )
        if scenario.automated:
            found.extend(_check_automated(scenario, addresses))
        found.extend(_check_public_code_targets(scenario))
        found.extend(
            _check_references(
                scenario,
                requirement_ids,
                acceptance_ids,
                use_case_ids,
                design_refs,
                code_targets,
                planned_source,
            )
        )
        found.extend(
            _check_oracle(
                scenario,
                requirement_ids | acceptance_ids | design_refs,
                acceptance_ids,
                conversation,
                developer,
            )
        )
    return found


def _check_automated(
    scenario: TestScenario, addresses: Counter[tuple[str, str | None]]
) -> list[TestFinding]:
    found: list[TestFinding] = []
    if not scenario.arrange:
        found.append(
            _scenario_error("missing-arrange", "automated scenario has no arrange step", scenario)
        )
    if not scenario.code_targets:
        found.append(
            _scenario_error(
                "missing-code-target", "automated scenario has no approved code target", scenario
            )
        )
    if scenario.test_name is not None and not _TEST_NAME.fullmatch(scenario.test_name):
        found.append(
            _scenario_error("invalid-test-name", "test name must match test_[a-z0-9_]+", scenario)
        )
    address = (scenario.target_file, scenario.test_name)
    if addresses[address] > 1:
        found.append(
            _scenario_error(
                "duplicate-test-address",
                "target file and test name must identify exactly one scenario",
                scenario,
                path=scenario.target_file,
            )
        )
    if not scenario.target_file.endswith(".py"):
        found.append(
            _scenario_error(
                "invalid-automated-target",
                "automated scenarios require a Python target file",
                scenario,
                path=scenario.target_file,
            )
        )
    return found


def _check_public_code_targets(scenario: TestScenario) -> list[TestFinding]:
    found: list[TestFinding] = []
    for target in scenario.code_targets:
        if _private_name(target.element.rsplit(".", 1)[-1]):
            found.append(
                _scenario_error(
                    "private-code-target",
                    f"code target {target.path}:{target.element} names private product API; "
                    "use an approved public operation instead",
                    scenario,
                    path=target.path,
                    trace_ref=target.element,
                )
            )
    return found


def _private_name(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _check_references(
    scenario: TestScenario,
    requirement_ids: set[str],
    acceptance_ids: set[str],
    use_case_ids: set[str],
    design_refs: set[str],
    code_targets: set[tuple[str, str]],
    planned_source: set[str],
) -> list[TestFinding]:
    found: list[TestFinding] = []
    for requirement_ref in scenario.requirements:
        if requirement_ref not in requirement_ids:
            found.append(_unknown("unknown-requirement", scenario, requirement_ref))
    for acceptance_ref in scenario.acceptance:
        key = _acceptance_key(acceptance_ref.requirement_id, acceptance_ref.criterion)
        if key not in acceptance_ids:
            found.append(_unknown("unknown-acceptance", scenario, key))
    for use_case_ref in scenario.use_cases:
        if use_case_ref not in use_case_ids:
            found.append(_unknown("unknown-use-case", scenario, use_case_ref))
    for design_ref in scenario.design_refs:
        if design_ref not in design_refs:
            found.append(_unknown("unknown-design-ref", scenario, design_ref))
    for target in scenario.code_targets:
        address = (target.path, target.element)
        if target.path not in planned_source or address not in code_targets:
            found.append(
                _scenario_error(
                    "unknown-code-target",
                    f"code target {target.path}:{target.element} does not resolve in approved code",
                    scenario,
                    path=target.path,
                    trace_ref=target.element,
                )
            )
    return found


def _check_oracle(
    scenario: TestScenario,
    artifact_refs: set[str],
    acceptance_ids: set[str],
    conversation: Sequence[ConversationEntry],
    developer: Author,
) -> list[TestFinding]:
    found: list[TestFinding] = []
    scenario_refs = {
        *scenario.requirements,
        *scenario.use_cases,
        *scenario.design_refs,
        *(
            _acceptance_key(reference.requirement_id, reference.criterion)
            for reference in scenario.acceptance
        ),
        *(reference.requirement_id for reference in scenario.acceptance),
    }
    for source in scenario.oracle.sources:
        if isinstance(source, ArtifactOracleSource):
            if source.ref not in artifact_refs:
                if _looks_like_code_reference(source.ref):
                    found.append(
                        _scenario_error(
                            "unknown-oracle-source",
                            f"oracle source {source.ref} is an implementation reference; "
                            "oracles must cite approved requirements, design or developer "
                            "entries and bind code only through code_targets",
                            scenario,
                            trace_ref=source.ref,
                        )
                    )
                else:
                    found.append(_unknown("unknown-oracle-source", scenario, source.ref))
            elif source.ref not in scenario_refs:
                found.append(
                    _scenario_error(
                        "unmapped-oracle-source",
                        f"oracle source {source.ref} is not mapped by this scenario",
                        scenario,
                        trace_ref=source.ref,
                    )
                )
            if source.acceptance is not None:
                key = _acceptance_key(source.acceptance.requirement_id, source.acceptance.criterion)
                if key not in acceptance_ids:
                    found.append(_unknown("unknown-oracle-acceptance", scenario, key))
        elif isinstance(source, DeveloperOracleSource):
            found.extend(_check_developer_source(scenario, source, conversation, developer))
    return found


def _looks_like_code_reference(reference: str) -> bool:
    return reference.startswith(("CodeModel:", "code:", "source:")) or ".py:" in reference


def _check_developer_source(
    scenario: TestScenario,
    source: DeveloperOracleSource,
    conversation: Sequence[ConversationEntry],
    developer: Author,
) -> list[TestFinding]:
    if source.entry_index >= len(conversation):
        return [
            _scenario_error(
                "developer-oracle-index",
                f"conversation entry {source.entry_index} does not exist",
                scenario,
            )
        ]
    entry = conversation[source.entry_index]
    found: list[TestFinding] = []
    if entry.role != "user" or entry.author != developer.name:
        found.append(
            _scenario_error(
                "developer-oracle-author",
                "developer oracle must point to an entry authored by the current developer",
                scenario,
            )
        )
    if canonical_sha256(entry) != source.entry_sha256:
        found.append(
            _scenario_error(
                "developer-oracle-hash",
                "developer oracle entry hash does not match the exact conversation entry",
                scenario,
            )
        )
    if source.excerpt not in entry.content:
        found.append(
            _scenario_error(
                "developer-oracle-excerpt",
                "developer oracle excerpt is not contained verbatim in the referenced entry",
                scenario,
            )
        )
    return found


COVERAGE_RULES = frozenset(
    {
        "missing-functional-coverage",
        "missing-acceptance-coverage",
        "missing-use-case-coverage",
        "missing-sequence-coverage",
    }
)


def _gap(rule: str, message: str, *, trace_ref: str) -> TestFinding:
    """A coverage gap is shown, not fatal (group-chat end-to-end run: 'acceptance condition
    CON-1#1 has no scenario' was asked as a question nobody could answer, three rounds); the
    planner still gets one correction for it, and the overview lists what has no test."""
    return TestFinding(rule=rule, severity="warning", message=message, trace_ref=trace_ref)


def _check_coverage(plan: TestPlan, inventory: TestInventory) -> list[TestFinding]:
    covered_requirements = {
        reference for scenario in plan.scenarios for reference in scenario.requirements
    } | {
        reference.requirement_id for scenario in plan.scenarios for reference in scenario.acceptance
    }
    covered_acceptance = {
        _acceptance_key(reference.requirement_id, reference.criterion)
        for scenario in plan.scenarios
        for reference in scenario.acceptance
    }
    covered_use_cases = {
        reference for scenario in plan.scenarios for reference in scenario.use_cases
    }
    covered_design = {
        reference for scenario in plan.scenarios for reference in scenario.design_refs
    }
    found: list[TestFinding] = []
    for reference in set(inventory.functional_requirements) - covered_requirements:
        found.append(
            _gap(
                "missing-functional-coverage",
                f"functional requirement {reference} has no scenario",
                trace_ref=reference,
            )
        )
    for reference in set(inventory.acceptance) - covered_acceptance:
        found.append(
            _gap(
                "missing-acceptance-coverage",
                f"acceptance condition {reference} has no scenario",
                trace_ref=reference,
            )
        )
    for reference in set(inventory.use_cases) - covered_use_cases:
        found.append(
            _gap(
                "missing-use-case-coverage",
                f"use case {reference} has no scenario",
                trace_ref=reference,
            )
        )
    for reference in set(inventory.sequences) - covered_design:
        found.append(
            _gap(
                "missing-sequence-coverage",
                f"sequence {reference} has no automated scenario or justified manual boundary",
                trace_ref=reference,
            )
        )
    return found


def _check_managed_files(plan: TestPlan, managed_files: Mapping[str, bytes]) -> list[TestFinding]:
    found: list[TestFinding] = []
    declared = {item.path: item for item in plan.managed_files}
    scenario_targets = {scenario.target_file for scenario in plan.scenarios}
    for path, item in declared.items():
        if not _safe_test_path(path) or path in _RESERVED:
            found.append(_error("unsafe-managed-path", "managed file path is unsafe", path=path))
        if item.origin == "adopted":
            if item.adoption_approval is None:
                found.append(
                    _error(
                        "unapproved-adoption",
                        "adopted file is not bound to a developer-accepted proposal option",
                        path=path,
                    )
                )
            if path not in scenario_targets and not path.endswith("conftest.py"):
                found.append(
                    _error(
                        "unmapped-adoption",
                        "adopted test file has no scenario mapping",
                        path=path,
                    )
                )
        elif item.adoption_approval is not None:
            found.append(
                _error(
                    "unexpected-adoption",
                    "generated file cannot carry adoption approval",
                    path=path,
                )
            )
        content = managed_files.get(path)
        if content is None:
            found.append(_error("missing-managed-file", "managed file is absent", path=path))
            continue
        if not isinstance(content, bytes):
            found.append(
                _error("managed-file-bytes", "managed file must be exact bytes", path=path)
            )
            continue
        if hashlib.sha256(content).hexdigest() != item.sha256:
            found.append(
                _error(
                    "managed-file-hash",
                    "managed file hash does not match its exact current bytes",
                    path=path,
                )
            )
    for path, content in managed_files.items():
        if path in _RESERVED:
            continue
        if not _safe_test_path(path):
            found.append(_error("unsafe-managed-path", "managed file path is unsafe", path=path))
        elif path not in declared:
            found.append(
                _error(
                    "unmanaged-file",
                    "current test content is not bound by managed_files",
                    path=path,
                )
            )
        if not isinstance(content, bytes):
            found.append(
                _error("managed-file-bytes", "managed file must be exact bytes", path=path)
            )
    return found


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


def _design_refs(design: DesignModel) -> set[str]:
    found = {f"actor:{item.name}" for item in design.actors}
    found |= {item.id for item in design.use_cases}
    found |= {f"use-case:{item.id}" for item in design.use_cases}
    found |= {f"class:{item.name}" for item in design.classes}
    found |= {f"sequence:{item.name}" for item in design.sequences}
    found |= {f"component:{item.name}" for item in design.components}
    found |= {f"node:{item.name}" for item in design.nodes}
    found |= {item.id for item in design.decisions}
    return found


def _acceptance_key(requirement_id: str, criterion: int) -> str:
    return f"{requirement_id}#{criterion}"


def _safe_test_path(value: str) -> bool:
    return _safe_relative_path(value) and PurePosixPath(value).parts[0] == "tests"


def _safe_relative_path(value: str) -> bool:
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        return False
    raw_parts = value.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        return False
    parts = PurePosixPath(value).parts
    return bool(parts) and not any(
        part in ("", ".", "..") or part.casefold() == ".git" for part in parts
    )


def _check_order(plan: TestPlan) -> list[TestFinding]:
    levels = {"unit": 0, "integration": 1, "system": 2, "acceptance": 3}
    scenario_order = sorted(
        plan.scenarios,
        key=lambda item: (levels[item.level], item.target_file, _scenario_id_order(item.id)),
    )
    found: list[TestFinding] = []
    if plan.scenarios != scenario_order:
        found.append(_error("plan-order", "scenarios must use deterministic level/file/id order"))
    if [item.path for item in plan.managed_files] != sorted(
        item.path for item in plan.managed_files
    ):
        found.append(_error("plan-order", "managed files must use deterministic path order"))
    return found


def _scenario_id_order(value: str) -> tuple[int, str]:
    prefix, separator, number = value.rpartition("-")
    return (int(number), "") if separator and prefix == "TST" and number.isdigit() else (0, value)


def _unknown(rule: str, scenario: TestScenario, reference: str) -> TestFinding:
    return _scenario_error(
        rule,
        f"reference {reference} does not resolve against approved inputs",
        scenario,
        trace_ref=reference,
    )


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
    scenario_id: str | None = None,
    path: str | None = None,
    trace_ref: str | None = None,
) -> TestFinding:
    finding_path = path if path is None or _safe_relative_path(path) else None
    if path is not None and finding_path is None:
        message = f"{message}: {path[:256]!r}"
    return TestFinding(
        rule=rule,
        severity="error",
        message=message,
        scenario_id=scenario_id,
        path=finding_path,
        trace_ref=trace_ref,
    )
