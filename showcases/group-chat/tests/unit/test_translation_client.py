"""Unit tests for the external translation adapter."""

from __future__ import annotations

import httpx

from group_chat.chat_service.wiring import TranslationClient


class FakeResponse:
    """Minimal stand-in for a successful httpx response."""

    def __init__(self, payload: dict[str, str]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, str]:
        return self.payload


class ErrorStatusResponse:
    """Stand-in for an HTTP response with an error status."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code

    def raise_for_status(self) -> None:
        request = httpx.Request("POST", "https://translate.example/api")
        response = httpx.Response(self.status_code, request=request)
        raise httpx.HTTPStatusError(
            "translation API error",
            request=request,
            response=response,
        )

    def json(self) -> dict[str, str]:
        return {}


class RecordingPost:
    """Callable fake for httpx.post that records its arguments."""

    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        url: str,
        *,
        json: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> object:
        self.calls.append(
            {
                "url": url,
                "json": json,
                "headers": headers,
                "timeout": timeout,
            }
        )
        return self.response


class TransportErrorPost:
    """Callable fake for httpx.post that raises a transport error."""

    def __init__(self, error: httpx.HTTPError) -> None:
        self.error = error
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        url: str,
        *,
        json: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> object:
        self.calls.append(
            {
                "url": url,
                "json": json,
                "headers": headers,
                "timeout": timeout,
            }
        )
        raise self.error


# @trace -> CON-1, D-10, D-27, D-34, REQ-6, UC-7, class:TranslationClient
def test_translation_client_posts_to_configured_endpoint_with_credentials(monkeypatch):
    # Arrange
    recording_post = RecordingPost(FakeResponse({"translatedText": "Hello"}))
    monkeypatch.setattr(httpx, "post", recording_post)
    client = TranslationClient(
        endpoint="https://translate.example/api",
        api_key="secret-key",
        timeout_seconds=5.0,
    )

    # Act
    translated = client.translate("Hallo", "de", "en")

    # Assert
    assert translated == "Hello"
    assert len(recording_post.calls) == 1
    request = recording_post.calls[0]
    assert request["url"] == "https://translate.example/api"
    assert request["headers"]["Authorization"] == "Bearer secret-key"
    assert request["headers"]["Accept"] == "application/json"
    assert request["json"]["text"] == "Hallo"
    assert request["json"]["source"] == "de"
    assert request["json"]["target"] == "en"
    assert request["timeout"] == 5.0


# @trace -> D-27, D-9, REQ-8, UC-7, class:TranslationClient
def test_translation_client_returns_none_on_api_error(monkeypatch):
    # Arrange
    client = TranslationClient(
        endpoint="https://translate.example/api",
        api_key="secret-key",
        timeout_seconds=5.0,
    )
    transport_post = TransportErrorPost(httpx.ConnectError("connection refused"))
    monkeypatch.setattr(httpx, "post", transport_post)

    # Act
    transport_result = client.translate("Hallo", "de", "fr")

    # Assert
    assert transport_result is None
    assert len(transport_post.calls) == 1
    assert transport_post.calls[0]["url"] == "https://translate.example/api"

    # Arrange
    error_status_post = RecordingPost(ErrorStatusResponse(500))
    monkeypatch.setattr(httpx, "post", error_status_post)

    # Act
    status_result = client.translate("Hallo", "de", "fr")

    # Assert
    assert status_result is None
    assert len(error_status_post.calls) == 1
    assert error_status_post.calls[0]["url"] == "https://translate.example/api"
