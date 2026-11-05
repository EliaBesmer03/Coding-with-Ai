import hashlib
from collections.abc import Mapping

import pytest

from aise.phases.codegen import (
    AddFile,
    DeleteFile,
    EditConflictError,
    ReplaceFile,
    apply_edits,
)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def assert_unchanged(actual: Mapping[str, str], expected: dict[str, str]) -> None:
    assert dict(actual) == expected


def test_add_file_changes_a_copy_and_previews_an_empty_before_side() -> None:
    current = {"README.md": "old\n"}

    applied = apply_edits(current, [AddFile(path="src/todo/new.py", content="VALUE = 1\n")])

    assert applied.files == {**current, "src/todo/new.py": "VALUE = 1\n"}
    assert applied.changed_paths == ["src/todo/new.py"]
    assert applied.previews == [("src/todo/new.py", "", "VALUE = 1\n")]
    assert_unchanged(current, {"README.md": "old\n"})


def test_add_file_is_a_noop_when_the_identical_target_already_exists() -> None:
    current = {"src/todo/new.py": "VALUE = 1\n"}

    applied = apply_edits(current, [AddFile(path="src/todo/new.py", content="VALUE = 1\n")])

    assert applied.files == current
    assert applied.changed_paths == []
    assert applied.previews == []


def test_add_file_conflicts_with_different_existing_content() -> None:
    with pytest.raises(EditConflictError, match=r"src/todo/new.py.*already exists"):
        apply_edits(
            {"src/todo/new.py": "old\n"},
            [AddFile(path="src/todo/new.py", content="new\n")],
        )


def test_replace_file_checks_hash_and_returns_before_after_preview() -> None:
    current = {"src/todo/app.py": "old\n"}

    applied = apply_edits(
        current,
        [
            ReplaceFile(
                path="src/todo/app.py",
                content="new\n",
                expected_sha256=digest("old\n"),
            )
        ],
    )

    assert applied.files == {"src/todo/app.py": "new\n"}
    assert applied.previews == [("src/todo/app.py", "old\n", "new\n")]
    assert_unchanged(current, {"src/todo/app.py": "old\n"})


def test_replace_file_with_identical_content_is_a_noop() -> None:
    current = {"src/todo/app.py": "same\n"}

    applied = apply_edits(
        current,
        [
            ReplaceFile(
                path="src/todo/app.py",
                content="same\n",
                expected_sha256=digest("same\n"),
            )
        ],
    )

    assert applied.changed_paths == []
    assert applied.previews == []


@pytest.mark.parametrize(
    ("current", "expected", "message"),
    [
        ({}, digest("old\n"), "missing"),
        ({"src/todo/app.py": "changed\n"}, digest("old\n"), "hash conflict"),
    ],
)
def test_replace_file_reports_missing_and_hash_conflicts_with_the_path(
    current: dict[str, str], expected: str, message: str
) -> None:
    with pytest.raises(EditConflictError, match=rf"src/todo/app.py.*{message}"):
        apply_edits(
            current,
            [ReplaceFile(path="src/todo/app.py", content="new\n", expected_sha256=expected)],
        )


def test_delete_file_checks_hash_and_previews_an_empty_after_side() -> None:
    current = {"src/todo/old.py": "old\n", "README.md": "keep\n"}

    applied = apply_edits(
        current,
        [DeleteFile(path="src/todo/old.py", expected_sha256=digest("old\n"))],
    )

    assert applied.files == {"README.md": "keep\n"}
    assert applied.changed_paths == ["src/todo/old.py"]
    assert applied.previews == [("src/todo/old.py", "old\n", "")]
    assert_unchanged(current, {"src/todo/old.py": "old\n", "README.md": "keep\n"})


def test_delete_file_is_a_noop_when_the_target_is_already_absent() -> None:
    applied = apply_edits(
        {},
        [DeleteFile(path="src/todo/old.py", expected_sha256=digest("old\n"))],
    )

    assert applied.files == {}
    assert applied.changed_paths == []
    assert applied.previews == []


def test_delete_file_reports_a_hash_conflict_with_the_path() -> None:
    with pytest.raises(EditConflictError, match=r"src/todo/old.py.*hash conflict"):
        apply_edits(
            {"src/todo/old.py": "changed\n"},
            [DeleteFile(path="src/todo/old.py", expected_sha256=digest("old\n"))],
        )


def test_one_invalid_edit_rejects_the_complete_set_without_mutating_input() -> None:
    current = {"src/todo/app.py": "current\n"}

    with pytest.raises(EditConflictError):
        apply_edits(
            current,
            [
                AddFile(path="src/todo/new.py", content="new\n"),
                ReplaceFile(
                    path="src/todo/app.py",
                    content="changed\n",
                    expected_sha256=digest("stale\n"),
                ),
            ],
        )

    assert_unchanged(current, {"src/todo/app.py": "current\n"})


def test_duplicate_operations_for_one_path_are_rejected_before_application() -> None:
    with pytest.raises(EditConflictError, match=r"src/todo/app.py.*multiple"):
        apply_edits(
            {},
            [
                AddFile(path="src/todo/app.py", content="first\n"),
                AddFile(path="src/todo/app.py", content="second\n"),
            ],
        )


@pytest.mark.parametrize(
    "path",
    [
        "../outside.py",
        "/absolute.py",
        "src\\todo\\app.py",
        "src/.git/config",
        "tests/test_app.py",
        "deploy/Dockerfile",
        "design/class.mmd",
        "requirements.md",
        "unknown.txt",
    ],
)
def test_unsafe_or_out_of_scope_paths_are_rejected_even_after_model_mutation(path: str) -> None:
    edit = AddFile(path="src/todo/app.py", content="safe\n")
    edit.path = path

    with pytest.raises(EditConflictError, match="path"):
        apply_edits({}, [edit])


def test_source_resources_readme_and_pyproject_are_valid_edit_targets() -> None:
    edits = [
        AddFile(path="src/todo/app.py", content=""),
        AddFile(path="src/todo/schema.json", content="{}\n"),
        AddFile(path="README.md", content="# Todo\n"),
        AddFile(path="pyproject.toml", content="[project]\n"),
    ]

    applied = apply_edits({}, edits)

    assert applied.changed_paths == sorted(edit.path for edit in edits)


def test_previews_and_changed_paths_are_sorted_independently_of_edit_order() -> None:
    applied = apply_edits(
        {},
        [
            AddFile(path="src/todo/z.py", content="z\n"),
            AddFile(path="README.md", content="readme\n"),
            AddFile(path="src/todo/a.py", content="a\n"),
        ],
    )

    assert applied.changed_paths == ["README.md", "src/todo/a.py", "src/todo/z.py"]
    assert [path for path, _, _ in applied.previews] == applied.changed_paths
