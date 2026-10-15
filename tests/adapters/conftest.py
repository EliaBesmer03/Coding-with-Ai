from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "todo"


def fixture_files() -> dict[str, str]:
    """The fixture project as {workspace-relative path: text}, like a Workspace provides it."""
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_text()
        for path in sorted(FIXTURE.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


@pytest.fixture
def todo_files() -> dict[str, str]:
    return fixture_files()
