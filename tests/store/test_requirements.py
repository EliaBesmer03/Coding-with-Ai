from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.store.errors import ArtifactFormatError
from aise.store.requirements import Requirement, RequirementsDoc, parse, render

ANALYST = Author(kind="agent", name="requirements-agent")

CANONICAL = """\
---
project: todo
version: 3
---

## REQ-1 · Add a task
- type: functional
- priority: must

As a user I want to add a task with a title.

**Acceptance**
- An empty title is rejected
- A new task appears at the end of the list

## REQ-2 · Mark a task as done
- type: functional
- priority: must
- source: "completing is \\"most\\" important"

As a user I want to mark a task as done
so that I see what is left.

**Acceptance**
- Done tasks are shown struck through

## NFR-1 · Fast list
- type: non-functional
- priority: should

## Open questions
- Should deleted tasks be recoverable?
- Is there more than one user?
"""

FULL_DOC = RequirementsDoc(
    project="todo",
    version=3,
    requirements=[
        Requirement(
            id="REQ-1",
            title="Add a task",
            type="functional",
            priority="must",
            description="As a user I want to add a task with a title.",
            acceptance=["An empty title is rejected", "A new task appears at the end of the list"],
        ),
        Requirement(
            id="REQ-2",
            title="Mark a task as done",
            type="functional",
            priority="must",
            source='completing is "most" important',
            description="As a user I want to mark a task as done\nso that I see what is left.",
            acceptance=["Done tasks are shown struck through"],
        ),
        Requirement(id="NFR-1", title="Fast list", type="non-functional", priority="should"),
    ],
    open_questions=["Should deleted tasks be recoverable?", "Is there more than one user?"],
)


def test_canonical_text_parses_into_the_full_document() -> None:
    assert parse(CANONICAL) == FULL_DOC


def test_render_of_parse_reproduces_canonical_text() -> None:
    assert render(parse(CANONICAL)) == CANONICAL


def test_parse_of_render_reproduces_the_document() -> None:
    assert parse(render(FULL_DOC)) == FULL_DOC


def test_hand_written_variations_are_tolerated() -> None:
    hand_written = """\
---
project: todo
version: 1
---
# Requirements of the todo app

##   REQ-1 - Add a task
* type: functional
* priority:   must
plain description

**Acceptance:**
- [ ] An empty title is rejected
- [x] A new task appears at the end
"""

    [requirement] = parse(hand_written).requirements

    assert requirement.title == "Add a task"
    assert requirement.priority == "must"
    assert requirement.acceptance == ["An empty title is rejected", "A new task appears at the end"]


def test_document_without_requirements_is_valid() -> None:
    doc = parse("---\nproject: todo\nversion: 1\n---\n")

    assert doc.requirements == []
    assert doc.open_questions == []


HEAD = "---\nproject: todo\nversion: 1\n---\n\n"
TYPED = "- type: functional\n- priority: must\n"


@pytest.mark.parametrize(
    ("text", "line", "message"),
    [
        ("project: todo\n", 1, "front-matter"),
        ("---\nproject: todo\nversion: one\n---\n", 3, "version"),
        (HEAD + "## REQ-1 · A\n- type: functional\n- priority: urgent\n", 8, "priority"),
        (HEAD + "## REQ-1 · A\n- priority: must\n", 6, "type"),
        (HEAD + "## REQ-x · A\n" + TYPED, 6, "REQ-n"),
        (HEAD + "## REQ-1\n" + TYPED, 6, "title"),
        (HEAD + "## NFR-1 · A\n" + TYPED, 7, "NFR"),
        (HEAD + "## REQ-1 · A\n" + TYPED + "- owner: bob\n", 9, "owner"),
        (HEAD + "## REQ-1 · A\n" + TYPED + "\n**Acceptance**\nnot a list item\n", 11, "list"),
        (HEAD + "stray text\n", 6, "stray"),
    ],
)
def test_malformed_input_names_the_line(text: str, line: int, message: str) -> None:
    with pytest.raises(ArtifactFormatError) as raised:
        parse(text)

    assert raised.value.line == line
    assert message.lower() in str(raised.value).lower()


def test_duplicate_ids_are_rejected_at_the_second_occurrence() -> None:
    text = (
        "---\nproject: todo\nversion: 1\n---\n\n"
        "## REQ-1 · A\n- type: functional\n- priority: must\n\n"
        "## REQ-1 · B\n- type: functional\n- priority: must\n"
    )

    with pytest.raises(ArtifactFormatError, match="duplicate") as raised:
        parse(text)

    assert raised.value.line == 10


def test_workspace_without_requirements_file_returns_an_empty_document(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo app")

    doc = ws.requirements()

    assert doc == RequirementsDoc(project="todo", version=0)


def test_save_requirements_writes_one_commit_and_bumps_the_version(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo app")

    first = ws.save_requirements(FULL_DOC.model_copy(update={"version": 0}), ANALYST, "Draft")
    second_doc = ws.requirements()
    ws.save_requirements(second_doc, ANALYST, "Refine")

    assert first.files == ["requirements.md"]
    assert second_doc.version == 1
    assert ws.requirements().version == 2
    assert ws.requirements().requirements == FULL_DOC.requirements


def test_hand_edited_file_with_errors_reports_the_path(tmp_path: Path) -> None:
    ws = Workspace.create(tmp_path / "ws", name="Todo", description="todo app")
    broken = "---\nproject: todo\nversion: 1\n---\n\n## REQ-1 · A\n- type: functional\n"
    ws.save([FileChange(path="requirements.md", content=broken)], ANALYST, "broken")

    with pytest.raises(ArtifactFormatError, match=r"requirements\.md:6"):
        ws.requirements()
