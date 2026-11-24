import os
from pathlib import Path

import pytest

from aise.phases.codegen import CodePlan
from aise.phases.testing import (
    TestingArtifactError,
    canonical_sha256,
    fingerprint,
    input_fingerprints,
    staged_workspace,
)
from aise.phases.testing import (
    tests_fingerprint as content_fingerprint,
)
from aise.store import Author, FileChange, Workspace

from ..codegen.conftest import todo_plan

AGENT = Author(kind="agent", name="testing-agent")


def populated_workspace(tmp_path: Path) -> tuple[Workspace, CodePlan]:
    target = Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")
    target.save(
        [
            FileChange(
                path="requirements.md",
                content=(
                    "---\nproject: todo\nversion: 1\n---\n\n"
                    "## REQ-1 · Add task\n- type: functional\n- priority: must\n"
                ),
            ),
            FileChange(path="design/design.json", content='{"components": []}\n'),
            FileChange(path="design/class.mmd", content="classDiagram\n  class Task\n"),
            FileChange(path="pyproject.toml", content='[project]\nname = "todo"\n'),
            FileChange(path="src/todo/app.py", content="VALUE = 1\n"),
            FileChange(path="tests/unit/test_app.py", content="def test_value(): assert True\n"),
            FileChange(path="tests/aise-report.json", content='{"old": true}\n'),
        ],
        AGENT,
        "approved snapshot",
    )
    return target, todo_plan()


def test_file_set_fingerprint_binds_paths_lengths_and_exact_bytes() -> None:
    original = fingerprint({"src/a.py": b"x", "src/b.py": b"yz"})

    assert original == fingerprint({"src/b.py": b"yz", "src/a.py": b"x"})
    assert original != fingerprint({"src/a.py": b"x", "src/c.py": b"yz"})
    assert original != fingerprint({"src/a.py": b"x\n", "src/b.py": b"yz"})
    with pytest.raises(TestingArtifactError, match="path"):
        fingerprint({"../outside": b"x"})


def test_input_fingerprints_change_only_with_their_owned_inputs(tmp_path: Path) -> None:
    target, code_plan = populated_workspace(tmp_path)
    before = input_fingerprints(target, code_plan)

    target.save([FileChange(path="src/todo/app.py", content="VALUE = 2\n")], AGENT, "source")
    after_source = input_fingerprints(target, code_plan)

    assert after_source.source_sha256 != before.source_sha256
    assert after_source.requirements_sha256 == before.requirements_sha256
    assert after_source.design_sha256 == before.design_sha256
    assert after_source.code_plan_sha256 == before.code_plan_sha256
    assert canonical_sha256(code_plan) == before.code_plan_sha256


@pytest.mark.parametrize(
    ("path", "content", "changed_field"),
    [
        (
            "requirements.md",
            "---\nproject: todo\nversion: 2\n---\n\n## REQ-1 · Add task\n",
            "requirements_sha256",
        ),
        ("design/class.mmd", "classDiagram\n  class RenamedTask\n", "design_sha256"),
        ("src/todo/app.py", "VALUE = 2\n", "source_sha256"),
    ],
)
def test_each_workspace_input_changes_only_its_owned_fingerprint(
    tmp_path: Path, path: str, content: str, changed_field: str
) -> None:
    target, code_plan = populated_workspace(tmp_path)
    before = input_fingerprints(target, code_plan)

    target.save([FileChange(path=path, content=content)], AGENT, "change one input")
    after = input_fingerprints(target, code_plan)

    for field in type(before).model_fields:
        assert (getattr(after, field) != getattr(before, field)) is (field == changed_field)


def test_code_plan_and_test_fingerprints_have_separate_ownership(tmp_path: Path) -> None:
    target, code_plan = populated_workspace(tmp_path)
    before_inputs = input_fingerprints(target, code_plan)
    before_tests = content_fingerprint(target)
    changed_plan = code_plan.model_copy(update={"version": "0.2.0"})

    after_inputs = input_fingerprints(target, changed_plan)
    target.save(
        [FileChange(path="tests/aise-report.json", content='{"new": true}\n')],
        AGENT,
        "change self-referential report",
    )
    assert content_fingerprint(target) == before_tests
    target.save(
        [FileChange(path="tests/unit/test_app.py", content="def test_value(): assert 1 == 1\n")],
        AGENT,
        "change tests",
    )

    assert after_inputs.code_plan_sha256 != before_inputs.code_plan_sha256
    assert after_inputs.requirements_sha256 == before_inputs.requirements_sha256
    assert after_inputs.design_sha256 == before_inputs.design_sha256
    assert after_inputs.source_sha256 == before_inputs.source_sha256
    assert canonical_sha256(changed_plan) != canonical_sha256(code_plan)
    assert content_fingerprint(target) != before_tests


def test_staging_uses_safe_snapshot_candidates_and_excludes_reports(tmp_path: Path) -> None:
    target, _ = populated_workspace(tmp_path)
    candidates = {"tests/unit/test_new.py": b"def test_new(): assert True\n"}

    with staged_workspace(target, candidates) as staged:
        assert (staged / "requirements.md").is_file()
        assert (staged / "src/todo/app.py").is_file()
        assert (staged / "tests/unit/test_new.py").read_bytes() == candidates[
            "tests/unit/test_new.py"
        ]
        assert not (staged / "tests/aise-report.json").exists()

    assert not staged.exists()


def test_staging_refuses_symlinks_in_the_approved_snapshot(tmp_path: Path) -> None:
    target, _ = populated_workspace(tmp_path)
    os.symlink(target.root / "requirements.md", target.root / "src/todo/link.py")

    with (
        pytest.raises(TestingArtifactError, match="symbolic link"),
        staged_workspace(target, {}),
    ):
        pass


def test_staging_never_follows_a_symlinked_input(tmp_path: Path) -> None:
    target = Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")
    target.save(
        [
            FileChange(
                path="requirements.md",
                content="---\nproject: todo\nversion: 1\n---\n\n## REQ-1 · Add task\n",
            ),
            FileChange(path="design/design.json", content='{"components": []}\n'),
            FileChange(path="pyproject.toml", content='[project]\nname = "todo"\n'),
            FileChange(path="src/todo/app.py", content="VALUE = 1\n"),
        ],
        AGENT,
        "approved snapshot",
    )
    os.symlink(target.root / "requirements.md", target.root / "src/todo/link.py")

    with pytest.raises(TestingArtifactError, match="symbolic link"), staged_workspace(target, {}):
        pass


@pytest.mark.parametrize(
    ("candidates", "message"),
    [
        ({"src/todo/app.py": b"x"}, "tests/"),
        ({"tests/aise-plan.json": b"x"}, "reserved"),
        ({"tests/unit/test_big.py": b"x" * (256 * 1024 + 1)}, "256 KiB"),
        (
            {f"tests/unit/test_{index}.py": b"x" * (240 * 1024) for index in range(19)},
            "4 MiB",
        ),
        ({f"tests/unit/test_{index}.py": b"" for index in range(65)}, "64 files"),
        ({"tests/unit/test_text.py": "not bytes"}, "bytes"),
    ],
)
def test_candidate_staging_enforces_path_size_and_count_limits(
    tmp_path: Path, candidates, message: str
) -> None:
    target, _ = populated_workspace(tmp_path)

    with pytest.raises(TestingArtifactError, match=message), staged_workspace(target, candidates):
        pass


def test_snapshot_requires_regular_files_and_owned_inputs(tmp_path: Path) -> None:
    target, code_plan = populated_workspace(tmp_path)
    (target.root / "design/design.json").unlink()

    with pytest.raises(TestingArtifactError, match=r"design/design\.json"):
        input_fingerprints(target, code_plan)

    target.save([FileChange(path="src/todo/app.py", content="VALUE = 2\n")], AGENT, "source")
    from aise.phases.testing.staging import source_snapshot

    with pytest.raises(TestingArtifactError, match="approved source"):
        source_snapshot(target, {"requirements.md": b"bad"})
    with pytest.raises(TestingArtifactError, match="bytes"):
        source_snapshot(target, {"src/todo/app.py": "text"})


def test_snapshot_ignores_python_bytecode_caches(tmp_path: Path) -> None:
    """Found in the expenses walkthrough: running the generated code locally left
    src/expenses/__pycache__/*.pyc in the workspace; the strength analysis decoded every
    snapshot file as UTF-8 and failed with UnicodeDecodeError. Caches are not source."""
    from aise.phases.testing.staging import source_snapshot

    target, code_plan = populated_workspace(tmp_path)
    before = input_fingerprints(target, code_plan)
    cache = target.root / "src/todo/__pycache__"
    cache.mkdir(parents=True)
    (cache / "app.cpython-313.pyc").write_bytes(b"\xf3\r\r\n\x00binary")

    snapshot = source_snapshot(target)

    assert not any("__pycache__" in path or path.endswith(".pyc") for path in snapshot)
    assert input_fingerprints(target, code_plan) == before
