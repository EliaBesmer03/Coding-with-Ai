import re
from pathlib import Path

from aise.store import ArtifactKind, Author, FileChange, Workspace
from aise.store.requirements import Requirement, RequirementsDoc

AGENT = Author(kind="agent", name="code-agent")

REQUIREMENTS = RequirementsDoc(
    project="todo",
    requirements=[
        Requirement(id="REQ-1", title="Add a task", type="functional", priority="must"),
        Requirement(id="REQ-2", title="Mark a task as done", type="functional", priority="must"),
        Requirement(id="REQ-3", title="Delete a task", type="functional", priority="should"),
    ],
)

DESIGN = {
    "design/use-case.mmd": "flowchart LR\n  %% @trace UC-1 -> REQ-1\n  %% @trace UC-2 -> REQ-2\n",
    "design/class.mmd": (
        "classDiagram\n"
        "  class TaskService\n"
        "  %% @trace TaskService -> REQ-2, REQ-3\n"
        "  class Task\n"
        "  %% @trace Task -> REQ-1\n"
    ),
}

CODE = {
    "src/todo/service.py": (
        "# @trace -> class:TaskService\n"
        "class TaskService:\n"
        "    # @trace -> REQ-3\n"
        "    def delete(self, task_id): ...\n"
    ),
    "src/todo/task.py": "# @trace -> class:Task\nclass Task:\n    pass\n",
    "tests/test_tasks.py": (
        "# @trace -> UC-1\n"
        "def test_add_task(): ...\n"
        "\n"
        "# @trace -> REQ-2\n"
        "def test_complete_task(): ...\n"
    ),
}


class NextDefinitionExtractor:
    """Stand-in for python-adapter: a tag belongs to the next class/def; counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]:
        self.calls += 1
        lines = text.splitlines()
        tags = []
        for number, line in enumerate(lines, start=1):
            tag = re.search(r"#\s*@trace\s*->\s*(.+)$", line)
            if not tag:
                continue
            following = lines[number] if number < len(lines) else ""
            definition = re.search(r"(?:class|def)\s+(\w+)", following)
            element = definition.group(1) if definition else None
            tags.append((element, number, [i.strip() for i in tag.group(1).split(",")]))
        return tags


def build(tmp_path: Path, extractor: NextDefinitionExtractor | None = None) -> Workspace:
    extractors = {ArtifactKind.CODE: extractor, ArtifactKind.TEST: extractor} if extractor else {}
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo", extractors=extractors)
    ws.save_requirements(REQUIREMENTS, AGENT, "requirements")
    ws.save([FileChange(path=p, content=c) for p, c in {**DESIGN, **CODE}.items()], AGENT, "all")
    return ws


def test_injected_extractor_adds_code_and_test_elements(tmp_path: Path) -> None:
    index = build(tmp_path, NextDefinitionExtractor()).trace_index()

    refs = [(r.kind, r.path, r.element) for r in index.where("REQ-3")]

    assert refs == [
        (ArtifactKind.DIAGRAM, "design/class.mmd", "class:TaskService"),
        (ArtifactKind.CODE, "src/todo/service.py", "delete"),
    ]
    assert [r.element for r in index.where("UC-1")] == ["test_add_task"]


def test_without_extractor_file_level_tags_are_found(tmp_path: Path) -> None:
    index = build(tmp_path).trace_index()

    [ref] = index.where("REQ-3")[1:]

    assert (ref.kind, ref.path, ref.element, ref.line) == (
        ArtifactKind.CODE,
        "src/todo/service.py",
        None,
        3,
    )


def test_code_tagged_with_design_elements_is_not_dangling(tmp_path: Path) -> None:
    index = build(tmp_path, NextDefinitionExtractor()).trace_index()

    assert index.dangling() == []
    assert index.issues == []


def test_realisations_follow_design_elements_and_use_cases(tmp_path: Path) -> None:
    index = build(tmp_path, NextDefinitionExtractor()).trace_index()

    realising_req1 = {(r.path, r.element) for r in index.realisations("REQ-1")}

    assert realising_req1 == {
        ("design/use-case.mmd", "use-case:UC-1"),
        ("design/class.mmd", "class:Task"),
        ("src/todo/task.py", "Task"),
        ("tests/test_tasks.py", "test_add_task"),
    }


def test_uncovered_lists_requirements_missing_design_code_or_tests(tmp_path: Path) -> None:
    index = build(tmp_path, NextDefinitionExtractor()).trace_index()

    [gap] = index.uncovered()

    assert gap.id == "REQ-3"
    assert (gap.design, gap.code, gap.test) == (True, True, False)
    assert gap.missing == ["test"]


def test_malformed_code_tag_is_an_issue(tmp_path: Path) -> None:
    ws = build(tmp_path)
    ws.save([FileChange(path="src/todo/bad.py", content="# @trace REQ-1\nx = 1\n")], AGENT, "x")

    [issue] = ws.trace_index().issues

    assert (issue.path, issue.line) == ("src/todo/bad.py", 1)


def test_unchanged_workspace_is_served_from_the_cache(tmp_path: Path) -> None:
    extractor = NextDefinitionExtractor()
    ws = build(tmp_path, extractor)

    first = ws.trace_index()
    calls_after_first = extractor.calls
    reopened = Workspace.open(
        ws.root, extractors={ArtifactKind.CODE: extractor, ArtifactKind.TEST: extractor}
    )
    second = reopened.trace_index()

    assert second == first
    assert extractor.calls == calls_after_first
    assert (ws.root / ".aise" / "trace.json").exists()


def test_hand_edit_invalidates_the_cache(tmp_path: Path) -> None:
    ws = build(tmp_path, NextDefinitionExtractor())
    ws.trace_index()
    tests_file = ws.root / "tests" / "test_tasks.py"
    tests_file.write_text(tests_file.read_text() + "\n# @trace -> REQ-3\ndef test_delete(): ...\n")

    assert ws.trace_index().uncovered() == []

    # second edit of the same, already modified file: `git status` stays " M"
    tests_file.write_text(CODE["tests/test_tasks.py"] + "\n# test_delete removed again\n")
    assert [gap.id for gap in ws.trace_index().uncovered()] == ["REQ-3"]


def test_cache_is_not_committed(tmp_path: Path) -> None:
    ws = build(tmp_path)
    ws.trace_index()

    assert ws.uncommitted_changes() == []
