"""Unit tests for the cached translation service."""

from __future__ import annotations

from group_chat.domain.entities import Message
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class CountingTranslationProvider(TranslationProvider):
    """Provider stub that records calls and returns deterministic translations."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self, text: str, source_language: str, target_language: str
    ) -> str | None:
        self.calls.append((text, source_language, target_language))
        if target_language == "en":
            return "Hello"
        if target_language == "fr":
            return "Bonjour"
        return None


class FailingTranslationProvider(TranslationProvider):
    """Provider stub that simulates the translation API failing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self, text: str, source_language: str, target_language: str
    ) -> str | None:
        self.calls.append((text, source_language, target_language))
        return None


class RecordingTranslationProvider(TranslationProvider):
    """Provider stub that records the exact arguments passed by the service."""

    def __init__(self, translated: str) -> None:
        self.translated = translated
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self, text: str, source_language: str, target_language: str
    ) -> str | None:
        self.calls.append((text, source_language, target_language))
        return self.translated


# @trace -> D-23, D-9, REQ-6, REQ-8, UC-7, class:TranslationService
def test_translation_is_cached_per_message_and_target() -> None:
    provider = CountingTranslationProvider()
    service = TranslationService(provider)
    message = Message(
        group_id=1,
        sender_id=2,
        sender_name="Anna",
        source_language="de",
        text="Hallo",
    )

    first_english = service.translate_message(message, "en")
    second_english = service.translate_message(message, "en")
    french = service.translate_message(message, "fr")

    assert first_english == "Hello"
    assert second_english == "Hello"
    assert french == "Bonjour"
    assert provider.calls == [("Hallo", "de", "en"), ("Hallo", "de", "fr")]


# @trace -> D-9, REQ-8, UC-7, class:TranslationService
def test_translation_returns_none_on_provider_failure() -> None:
    provider = FailingTranslationProvider()
    service = TranslationService(provider)
    message = Message(
        group_id=1,
        sender_id=3,
        sender_name="Klaus",
        source_language="de",
        text="Guten Tag",
    )

    result = service.translate_message(message, "en")

    assert result is None
    assert provider.calls == [("Guten Tag", "de", "en")]


# @trace -> D-22, D-34, D-8, REQ-6, UC-7, sequence:read-messages-in-own-language
def test_translation_uses_message_source_language() -> None:
    provider = RecordingTranslationProvider("Hello there")
    service = TranslationService(provider)
    message = Message(
        group_id=1,
        sender_id=4,
        sender_name="Lena",
        source_language="de",
        text="Hallo zusammen",
    )

    translated = service.translate_message(message, "en")

    assert translated == "Hello there"
    assert provider.calls == [("Hallo zusammen", "de", "en")]
