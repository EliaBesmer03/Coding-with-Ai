"""Focused validation of hash-safe test edits and oracle-strength checks."""

import hashlib

import pytest

from aise.phases.codegen import AddFile, DeleteFile, ReplaceFile
from aise.phases.testing import AdoptionApproval, ManagedTestFile, TestPlan
from aise.phases.testing.revision import (
    TestEditConflictError as EditConflict,
)
from aise.phases.testing.revision import (
    apply_test_edits,
    predicted_nodeids,
    refreshed_plan,
    restore_weakened_tests,
    revision_input_sha256,
    weakened_oracles,
)

from .conftest import approved_inputs, valid_plan


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def files() -> dict[str, str]:
    return {
        "tests/unit/test_service.py": ("def test_add_task():\n    assert 1 == 1\n"),
        "tests/unit/test_other.py": "def test_other():\n    assert 2 == 2\n",
    }


def approved_plan() -> TestPlan:
    bytes_by_path = {path: text.encode() for path, text in files().items()}
    return valid_plan(approved_inputs()[-1], bytes_by_path)


def test_add_replace_and_delete_edits_are_ordered_and_previewed_once() -> None:
    current = files()

    applied = apply_test_edits(
        current,
        [
            ReplaceFile(
                path="tests/unit/test_service.py",
                content="def test_add_task():\n    assert True\n",
                expected_sha256=digest(current["tests/unit/test_service.py"]),
            ),
            AddFile(path="tests/unit/test_new.py", content="def test_new():\n    assert 3 == 3\n"),
            DeleteFile(
                path="tests/unit/test_other.py",
                expected_sha256=digest(current["tests/unit/test_other.py"]),
            ),
        ],
    )

    assert applied.changed_paths == [
        "tests/unit/test_new.py",
        "tests/unit/test_other.py",
        "tests/unit/test_service.py",
    ]
    assert applied.files["tests/unit/test_new.py"].startswith("def test_new")
    assert "tests/unit/test_other.py" not in applied.files
    assert applied.previews[1][2] == ""
    assert current == files()


@pytest.mark.parametrize(
    ("edits", "message"),
    [
        (
            [
                AddFile(path="tests/unit/test_new.py", content="x"),
                AddFile(path="tests/unit/test_new.py", content="y"),
            ],
            "more than once",
        ),
        ([AddFile(path="src/todo/service.py", content="x")], "scope"),
        ([AddFile(path="tests/aise-report.json", content="x")], "scope"),
        ([AddFile(path="tests/x.py", content="x")], "already exists"),
        (
            [ReplaceFile(path="tests/missing.py", content="x", expected_sha256="a" * 64)],
            "missing",
        ),
        (
            [DeleteFile(path="tests/unit/test_other.py", expected_sha256="a" * 64)],
            "hash conflict",
        ),
    ],
)
def test_unsafe_or_stale_edits_are_rejected(edits, message: str) -> None:
    with pytest.raises(EditConflict, match=message):
        apply_test_edits(
            {
                **files(),
                "tests/unit/test_new.py": "def test_existing(): pass\n",
                "tests/x.py": "def test_existing(): pass\n",
            },
            edits,
        )


def test_unchanged_edits_produce_no_preview_but_keep_the_file() -> None:
    current = files()
    before = current["tests/unit/test_service.py"]

    applied = apply_test_edits(
        current,
        [
            ReplaceFile(
                path="tests/unit/test_service.py",
                content=before,
                expected_sha256=digest(before),
            )
        ],
    )

    assert applied.files == current
    assert applied.changed_paths == []
    assert applied.previews == []


def test_refreshed_plan_preserves_adoption_provenance_and_only_current_files() -> None:
    plan = approved_plan()
    original = next(
        item for item in plan.managed_files if item.path == "tests/unit/test_service.py"
    )
    approved = AdoptionApproval(proposal_id="proposal-1", option_index=0, option_sha256="a" * 64)
    adopted = ManagedTestFile(
        path=original.path,
        sha256=original.sha256,
        origin="adopted",
        adoption_approval=approved,
    )
    plan = plan.model_copy(
        update={
            "managed_files": [
                adopted if item.path == original.path else item for item in plan.managed_files
            ]
        }
    )

    refreshed = refreshed_plan(plan, files())

    by_path = {item.path: item for item in refreshed.managed_files}
    assert by_path["tests/unit/test_service.py"].origin == "adopted"
    assert by_path["tests/unit/test_service.py"].adoption_approval == approved
    assert by_path["tests/unit/test_other.py"].origin == "generated"
    assert by_path["tests/unit/test_service.py"].sha256 == digest(
        files()["tests/unit/test_service.py"]
    )


def test_predicted_nodeids_are_conservative_for_other_or_missing_files() -> None:
    plan = approved_plan()
    every = [
        "tests/unit/test_service.py::test_add_task",
        "tests/unit/test_service.py::test_complete_task",
        "tests/unit/test_service.py::test_response_time",
    ]

    assert predicted_nodeids(plan, ["tests/unit/test_service.py"]) == every
    assert predicted_nodeids(plan, ["tests/new.py"]) == every


def test_weakened_oracles_compare_assertions_and_pytest_raises_per_test() -> None:
    before = {
        "tests/unit/test_service.py": (
            "import pytest\n\n"
            "def test_add_task():\n    assert 1 == 1\n    assert 2 == 2\n\n"
            "def test_raise():\n    with pytest.raises(ValueError):\n        raise ValueError\n"
        )
    }
    after = {
        "tests/unit/test_service.py": (
            "def test_add_task():\n    assert 1 == 1\n\ndef test_raise():\n    raise ValueError\n"
        )
    }

    assert weakened_oracles(
        before,
        after,
        [
            "tests/unit/test_service.py::test_add_task",
            "tests/unit/test_service.py::test_raise",
            "tests/unit/test_service.py::test_missing",
            "tests/no_qualname.py",
        ],
    ) == [
        "tests/unit/test_service.py::test_add_task",
        "tests/unit/test_service.py::test_raise",
    ]


def test_revision_input_hash_binds_inputs_plan_and_exact_test_bytes() -> None:
    plan = approved_plan()
    original = revision_input_sha256(plan, files())
    changed = revision_input_sha256(plan, {**files(), "tests/unit/test_other.py": "changed"})
    changed_plan = revision_input_sha256(
        plan.model_copy(update={"line_coverage_target": 0.9}), files()
    )

    assert original != changed
    assert original != changed_plan
    assert original == revision_input_sha256(plan, dict(reversed(list(files().items()))))


def test_a_weakened_test_is_restored_and_the_rest_of_the_edit_is_kept() -> None:
    """Group-chat e2e run (P7): to fix one red test the editor rewrote the whole file and
    dropped an assertion from another, green test in it; the oracle gate refused the whole
    revision, three times in a row, each time over a different test. The weakened test is put
    back as it was; the fix to the other test stays."""
    before = {
        "tests/unit/test_chat.py": (
            "def test_fixed():\n    assert 1 == 2\n\n\n"
            "class TestLatency:\n"
            "    def test_latency(self):\n        assert 1 == 1\n        assert 2 == 2\n"
        )
    }
    after = {
        "tests/unit/test_chat.py": (
            "def test_fixed():\n    assert 1 == 1\n\n\n"
            "class TestLatency:\n"
            "    def test_latency(self):\n        assert 1 == 1\n"
        )
    }
    nodeids = [
        "tests/unit/test_chat.py::test_fixed",
        "tests/unit/test_chat.py::TestLatency::test_latency",
    ]

    restored, names = restore_weakened_tests(before, after, nodeids)

    assert names == ["tests/unit/test_chat.py::TestLatency::test_latency"]
    assert restored["tests/unit/test_chat.py"] == (
        "def test_fixed():\n    assert 1 == 1\n\n\n"
        "class TestLatency:\n"
        "    def test_latency(self):\n        assert 1 == 1\n        assert 2 == 2\n"
    )
    assert weakened_oracles(before, restored, nodeids) == []


def test_a_deleted_test_is_appended_again() -> None:
    before = {
        "tests/test_a.py": "def test_a():\n    assert True\n\n\ndef test_b():\n    assert 1\n"
    }
    after = {"tests/test_a.py": "def test_a():\n    assert True\n"}

    restored, names = restore_weakened_tests(before, after, ["tests/test_a.py::test_b"])

    assert names == ["tests/test_a.py::test_b"]
    assert weakened_oracles(before, restored, ["tests/test_a.py::test_b"]) == []
    assert "def test_a():" in restored["tests/test_a.py"]


def test_a_restored_test_brings_back_the_imports_it_needs() -> None:
    """Group-chat e2e run (P7): the editor removed `import httpx` with the assertion that used
    it; the restored test then failed the type check on `httpx`."""
    before = {
        "tests/test_a.py": (
            "import httpx\nimport pytest\n\n\n"
            "def test_a():\n    with pytest.raises(httpx.ReadTimeout):\n        pass\n"
        )
    }
    after = {"tests/test_a.py": "import pytest\n\n\ndef test_a():\n    pass\n"}

    restored, names = restore_weakened_tests(before, after, ["tests/test_a.py::test_a"])

    assert names == ["tests/test_a.py::test_a"]
    content = restored["tests/test_a.py"]
    assert content.startswith("import httpx\nimport pytest\n")
    assert content.count("import pytest") == 1
