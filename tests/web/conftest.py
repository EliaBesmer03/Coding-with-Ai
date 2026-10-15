from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aise.core import ScriptedLLM
from aise.web.app import Settings, create_app

ORIGIN = "http://127.0.0.1:8000"


def make_settings(tmp_path: Path, llm: ScriptedLLM | None = None) -> Settings:
    return Settings(
        workspaces=tmp_path / "workspaces",
        showcases=tmp_path / "showcases",
        port=8000,
        stand_in=True,
        llm=llm or ScriptedLLM([]),
        heartbeat_s=0.05,
    )


def make_client(settings: Settings, raise_errors: bool = True) -> TestClient:
    return TestClient(
        create_app(settings),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
        raise_server_exceptions=raise_errors,
        follow_redirects=False,
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make_client(make_settings(tmp_path)) as test_client:
        yield test_client
