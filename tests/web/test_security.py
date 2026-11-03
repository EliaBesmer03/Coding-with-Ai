from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from .conftest import ORIGIN, make_client, make_settings


def test_every_response_carries_the_security_headers(client: TestClient) -> None:
    response = client.get("/")

    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    # same-origin: the browser sends the real Origin for plain form posts (no-referrer made it
    # "null" and broke "Create project"); nothing is sent to other sites
    assert response.headers["referrer-policy"] == "same-origin"


def test_htmx_eval_is_disabled(client: TestClient) -> None:
    assert '"allowEval":false' in client.get("/").text.replace(" ", "")


@pytest.mark.parametrize("host", ["evil.example:8000", "127.0.0.1:9999", "192.168.1.5:8000"])
def test_foreign_host_headers_are_rejected(client: TestClient, host: str) -> None:
    response = client.get("/", headers={"Host": host})

    assert response.status_code == 403


def test_localhost_by_name_is_accepted(client: TestClient) -> None:
    assert client.get("/", headers={"Host": "localhost:8000"}).status_code == 200


def test_post_from_a_foreign_origin_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/projects",
        data={"name": "x", "description": "y"},
        headers={"Origin": "http://evil.example"},
    )

    assert response.status_code == 403
    assert not (client.app.state.settings.workspaces / "x").exists()  # type: ignore[attr-defined]


def test_post_without_origin_or_referer_is_rejected(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as plain:
        plain.headers.pop("Origin")
        response = plain.post("/projects", data={"name": "x", "description": "y"})

    assert response.status_code == 403


def test_post_with_same_origin_referer_is_accepted(tmp_path: Path) -> None:
    with make_client(make_settings(tmp_path)) as plain:
        plain.headers.pop("Origin")
        response = plain.post(
            "/projects", data={"name": "x", "description": "y"}, headers={"Referer": f"{ORIGIN}/"}
        )

    assert response.status_code == 303


def test_server_errors_show_no_details(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(make_settings(tmp_path), raise_errors=False) as failing:
        registry = failing.app.state.projects  # type: ignore[attr-defined]
        monkeypatch.setattr(
            registry, "list", lambda: (_ for _ in ()).throw(RuntimeError("db password=hunter2"))
        )

        response = failing.get("/")

    assert response.status_code == 500
    assert "hunter2" not in response.text
    assert "Traceback" not in response.text
    assert "went wrong" in response.text


def test_project_descriptions_are_escaped(client: TestClient) -> None:
    client.post("/projects", data={"name": "Evil", "description": "<script>alert(1)</script>"})

    page = client.get("/").text

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_a_null_origin_falls_back_to_the_referer(tmp_path: Path) -> None:
    """Browsers send `Origin: null` for form posts under some referrer policies."""
    with make_client(make_settings(tmp_path)) as plain:
        plain.headers.pop("Origin")
        with_referer = plain.post(
            "/projects",
            data={"name": "x", "description": "y"},
            headers={"Origin": "null", "Referer": f"{ORIGIN}/"},
        )
        without = plain.post(
            "/projects", data={"name": "z", "description": "y"}, headers={"Origin": "null"}
        )

    assert with_referer.status_code == 303
    assert without.status_code == 403
