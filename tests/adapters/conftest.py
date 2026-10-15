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


def _docker_running() -> bool:
    import subprocess

    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.fixture(autouse=True)
def _skip_docker_tests_without_daemon(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("docker") and not _docker_running():
        pytest.skip("Docker daemon not reachable - start Docker Desktop to run -m docker tests")
