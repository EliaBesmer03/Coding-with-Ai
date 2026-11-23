import hashlib

from aise.phases.testing import (
    AdoptionApproval,
    DeveloperOracleSource,
    build_inventory,
    canonical_sha256,
    check_test_plan,
)

from .conftest import DEVELOPER, approved_inputs, developer_entry, managed_test_bytes, valid_plan


def checked(plan=None, *, files=None, conversation=()):
    requirements, design, code_plan, code, expected = approved_inputs()
    managed = files or managed_test_bytes()
    candidate = plan or valid_plan(expected, managed)
    return check_test_plan(
        candidate,
        requirements,
        design,
        code_plan,
        code,
        expected,
        conversation,
        DEVELOPER,
        managed,
    )


def test_inventory_is_deterministic_and_complete() -> None:
    requirements, design, code_plan, code, _ = approved_inputs()

    inventory = build_inventory(requirements, design, code_plan, code)

    assert inventory.functional_requirements == ("REQ-1", "REQ-2")
    assert inventory.acceptance == ("NFR-1#1", "REQ-1#1", "REQ-2#1")
    assert inventory.use_cases == ("UC-1", "UC-2")
    assert inventory.sequences == ("sequence:add-task", "sequence:complete-task")
    assert "class:TaskService" in inventory.design_refs
    assert ("src/todo/service.py", "TaskService.add") in inventory.code_targets
    assert all(
        not (
            element.rsplit(".", 1)[-1].startswith("_")
            and not element.rsplit(".", 1)[-1].startswith("__")
        )
        for _, element in inventory.code_targets
    )


def test_complete_plan_has_no_findings() -> None:
    assert checked() == []


def test_missing_functional_acceptance_use_case_and_sequence_coverage_is_reported() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    plan.scenarios = [plan.scenarios[2]]

    found = checked(plan)

    assert {(item.rule, item.trace_ref) for item in found} >= {
        ("missing-functional-coverage", "REQ-1"),
        ("missing-functional-coverage", "REQ-2"),
        ("missing-acceptance-coverage", "REQ-1#1"),
        ("missing-use-case-coverage", "UC-1"),
        ("missing-sequence-coverage", "sequence:add-task"),
    }


def test_justified_manual_acceptance_can_cover_a_non_automatable_boundary() -> None:
    *_, expected = approved_inputs()
    files = {
        **managed_test_bytes(),
        "tests/acceptance.md": b"Check the visual completion indicator.\n",
    }
    plan = valid_plan(expected, files)
    manual = plan.scenarios[1].model_copy(
        update={
            "level": "acceptance",
            "automated": False,
            "oracle": plan.scenarios[1].oracle.model_copy(update={"kind": "manual"}),
            "target_file": "tests/acceptance.md",
            "test_name": None,
            "manual_reason": "The approved visual indicator has no machine-readable interface.",
            "code_targets": [],
        }
    )
    plan.scenarios = [plan.scenarios[0], plan.scenarios[2], manual]

    assert checked(plan, files=files) == []


def test_unknown_references_and_code_targets_are_resolved_independently() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    scenario = plan.scenarios[0]
    scenario.requirements = ["REQ-99"]
    scenario.acceptance = [scenario.acceptance[0].model_copy(update={"criterion": 99})]
    scenario.use_cases = ["UC-99"]
    scenario.design_refs = ["sequence:missing"]
    scenario.code_targets[0].element = "TaskService.missing"

    found = checked(plan)

    assert {item.rule for item in found} >= {
        "unknown-requirement",
        "unknown-acceptance",
        "unknown-use-case",
        "unknown-design-ref",
        "unknown-code-target",
    }


def test_oracle_artifact_sources_must_resolve_without_using_code_as_truth() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    source = plan.scenarios[0].oracle.sources[0]
    source.ref = "implementation-current-output"

    found = checked(plan)

    assert any(
        item.rule == "unknown-oracle-source" and item.scenario_id == "TST-1" for item in found
    )


def test_oracle_code_reference_is_rejected_with_actionable_finding() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    source = plan.scenarios[0].oracle.sources[0]
    source.ref = "CodeModel:src/todo/service.py:TaskService.add"

    found = checked(plan)

    assert any(
        item.rule == "unknown-oracle-source"
        and item.scenario_id == "TST-1"
        and "implementation reference" in item.message
        for item in found
    )


def test_oracle_source_must_belong_to_the_scenario_not_only_exist_globally() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    source = plan.scenarios[0].oracle.sources[0]
    source.ref = "REQ-2"

    found = checked(plan)

    assert any(item.rule == "unmapped-oracle-source" for item in found)


def test_developer_oracle_binds_exact_entry_author_timestamp_and_excerpt() -> None:
    *_, expected = approved_inputs()
    entry = developer_entry()
    plan = valid_plan(expected)
    plan.scenarios[0].oracle.sources = [
        DeveloperOracleSource(
            entry_index=0,
            entry_sha256=canonical_sha256(entry),
            excerpt="exactly two seconds",
        )
    ]

    assert checked(plan, conversation=[entry]) == []


def test_developer_oracle_rejects_wrong_hash_author_excerpt_and_index() -> None:
    *_, expected = approved_inputs()
    entry = developer_entry()
    plan = valid_plan(expected)
    plan.scenarios[0].oracle.sources = [
        DeveloperOracleSource(
            entry_index=0,
            entry_sha256="0" * 64,
            excerpt="not present",
        ),
        DeveloperOracleSource(
            entry_index=4,
            entry_sha256=canonical_sha256(entry),
            excerpt="exactly two seconds",
        ),
    ]
    other_author = entry.model_copy(update={"author": "someone-else"})

    found = checked(plan, conversation=[other_author])

    assert {item.rule for item in found} >= {
        "developer-oracle-author",
        "developer-oracle-hash",
        "developer-oracle-excerpt",
        "developer-oracle-index",
    }


def test_input_fingerprints_package_and_coverage_thresholds_are_independently_checked() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    plan.package = "other"
    plan.inputs = plan.inputs.model_copy(update={"source_sha256": "0" * 64})
    plan.line_coverage_target = 0.79
    plan.branch_coverage_target = 0.69

    found = checked(plan)

    assert {item.rule for item in found} >= {
        "package-mismatch",
        "input-fingerprint",
        "coverage-target",
    }


def test_managed_files_bind_exact_current_bytes_and_all_scenario_targets() -> None:
    *_, expected = approved_inputs()
    files = managed_test_bytes()
    plan = valid_plan(expected, files)
    plan.managed_files[0].sha256 = "0" * 64
    plan.scenarios[0].target_file = "tests/unit/test_unmanaged.py"

    found = checked(plan, files=files)

    assert {item.rule for item in found} >= {"managed-file-hash", "unmanaged-target"}


def test_unplanned_current_test_files_are_not_silently_absorbed() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    files = {
        **managed_test_bytes(),
        "tests/test_existing.py": b"def test_existing(): assert True\n",
    }
    before = files.copy()

    found = checked(plan, files=files)

    assert any(
        item.rule == "unmanaged-file" and item.path == "tests/test_existing.py" for item in found
    )
    assert files == before


def test_adopted_file_requires_accepted_option_and_exact_unchanged_bytes() -> None:
    *_, expected = approved_inputs()
    files = managed_test_bytes()
    plan = valid_plan(expected, files)
    managed = plan.managed_files[0]
    managed.origin = "adopted"
    managed.adoption_approval = AdoptionApproval(
        proposal_id="adopt-existing-tests",
        option_index=0,
        option_sha256="e" * 64,
    )

    assert checked(plan, files=files) == []

    changed = {managed.path: files[managed.path] + b"# changed\n"}
    found = checked(plan, files=changed)
    assert any(item.rule == "managed-file-hash" for item in found)
    assert hashlib.sha256(files[managed.path]).hexdigest() == managed.sha256


def test_automated_scenarios_require_arrangement_code_target_and_unique_test_address() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    plan.scenarios[0].arrange = []
    plan.scenarios[0].code_targets = []
    plan.scenarios[1].test_name = plan.scenarios[0].test_name

    found = checked(plan)

    assert {item.rule for item in found} >= {
        "missing-arrange",
        "missing-code-target",
        "duplicate-test-address",
    }


def test_private_code_targets_are_rejected_before_test_generation() -> None:
    *_, expected = approved_inputs()
    private_plan = valid_plan(expected, {})
    private_plan.scenarios[0].code_targets[0].element = "TaskRepository._tasks"
    private_plan.scenarios[1].code_targets[0].element = "TaskService._repository"

    found = checked(private_plan, files={})

    private_findings = [item for item in found if item.rule == "private-code-target"]
    assert len(private_findings) == 2
    assert private_findings[0].scenario_id == "TST-1"
    assert "TaskRepository._tasks" in private_findings[0].message
    assert private_findings[1].scenario_id == "TST-2"
    assert "TaskService._repository" in private_findings[1].message


def test_plan_order_compares_scenario_ids_numerically_past_nine() -> None:
    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    first, second, third = plan.scenarios
    plan.scenarios = [
        first.model_copy(update={"id": "TST-2"}),
        second.model_copy(update={"id": "TST-10"}),
        third.model_copy(update={"id": "TST-11"}),
    ]

    found = checked(plan)

    assert not any(item.rule == "plan-order" for item in found)

    *_, expected = approved_inputs()
    plan = valid_plan(expected)
    plan.scenarios.reverse()
    plan.scenarios[0].target_file = "tests//unit/test_service.py"

    found = checked(plan)

    assert {item.rule for item in found} >= {"plan-order", "unsafe-test-path"}


def test_plan_check_is_deterministic_and_does_not_mutate_inputs() -> None:
    *_, expected = approved_inputs()
    files = managed_test_bytes()
    plan = valid_plan(expected, files)
    before_plan = plan.model_dump_json()
    before_files = files.copy()

    first = checked(plan, files=files)
    second = checked(plan, files=files)

    assert first == second
    assert plan.model_dump_json() == before_plan
    assert files == before_files
