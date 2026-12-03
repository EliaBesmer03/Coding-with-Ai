"""Cached translation of stored messages into a reader's sign-up language."""

from __future__ import annotations

from group_chat.domain.entities import Message
from group_chat.translation.provider import TranslationProvider


# @trace -> class:TranslationService, UC-4, UC-6, UC-7, REQ-4, REQ-6, REQ-7, REQ-8, REQ-9, NFR-1, NFR-2, CON-1
class TranslationService:
    """Translates a message from its stored source language into a target language.

    Successful translations are cached per message id and target language.
    Provider errors and timeouts yield ``None`` so that the already displayed
    original text remains visible and the conversation view is never blocked.
    """

    # @trace -> class:TranslationService, UC-7, REQ-6, REQ-8, CON-1
    def __init__(self, provider: TranslationProvider) -> None:
        self.__provider: TranslationProvider = provider
        self.__cache: dict[tuple[int, str], str] = {}
        self.__messages: list[Message] = []

    # @trace -> class:TranslationService, UC-4, UC-6, UC-7, REQ-4, REQ-6, REQ-7, REQ-8, REQ-9, NFR-1, NFR-2, CON-1
    # @trace -> REQ-11
    def translate_message(self, message: Message, target_language: str) -> str | None:
        """Return the translation of ``message`` into ``target_language``.

        The source language is the language stored on the message at send time;
        no language detection is performed. ``None`` is returned when the
        translation provider fails or does not answer in time.
        """
        key = (message.id, target_language)
        cached = self.__cache.get(key)
        if cached is not None:
            return cached

        self.__messages.append(message)

        try:
            translated = self.__provider.translate(
                message.text,
                message.source_language,
                target_language,
            )
        except Exception:
            return None

        if translated is None:
            return None

        self.__cache[key] = translated
        return translated
