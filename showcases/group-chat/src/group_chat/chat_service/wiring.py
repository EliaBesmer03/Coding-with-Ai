"""Wiring of configured repositories, translation service, realtime hub and controller."""

# @trace -> class:ChatController, UC-1, REQ-1, UC-2, REQ-2, UC-3, REQ-3, UC-4, REQ-4, UC-5, REQ-5, UC-6, REQ-7, UC-7, REQ-6, CON-1, CON-2, NFR-2
from __future__ import annotations

import os
from typing import Any

import httpx

from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService

from group_chat.chat_service.controller import DEFAULT_SUPPORTED_LANGUAGES, ChatController
from group_chat.chat_service.user_repository import UserRepository

DEFAULT_DATABASE_PATH: str = "data/chat.db"
DEFAULT_TIMEOUT_SECONDS: float = 5.0


# @trace -> class:TranslationClient, UC-7, REQ-6, REQ-8, CON-1
class TranslationClient(TranslationProvider):
    """Adapter for the configured external translation API.

    The endpoint and API key are read from server configuration and never
    reach the browser. Calls are bounded by ``timeout_seconds``; any error or
    timeout yields ``None`` so the caller keeps the already displayed original
    text.
    """

    # @trace -> class:TranslationClient, UC-7, REQ-6, REQ-8, CON-1
    def __init__(
        self,
        endpoint: str,
        api_key: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.__endpoint: str = endpoint
        self.__api_key: str = api_key
        self.__timeout_seconds: float = timeout_seconds

    # @trace -> class:TranslationClient, UC-7, REQ-6, REQ-8, CON-1
    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str | None:
        """Translate ``text`` from ``source_language`` into ``target_language``."""
        if not text or not self.__endpoint:
            return None
        payload: dict[str, str] = {
            "q": text,
            "text": text,
            "source": source_language,
            "target": target_language,
            "source_language": source_language,
            "target_language": target_language,
        }
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.__api_key:
            headers["Authorization"] = "Bearer " + self.__api_key
        try:
            response = httpx.post(
                self.__endpoint,
                json=payload,
                headers=headers,
                timeout=self.__timeout_seconds,
            )
            response.raise_for_status()
            data: Any = response.json()
        except Exception:
            return None
        return self.__extract_translation(data)

    # @trace -> class:TranslationClient, UC-7, REQ-6, REQ-8, CON-1
    def __extract_translation(self, data: Any) -> str | None:
        """Pick the translated text out of a JSON response, or return None."""
        if isinstance(data, str):
            return data or None
        if not isinstance(data, dict):
            return None
        for key in ("translatedText", "translation", "translated_text", "text"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
        nested = data.get("data")
        if isinstance(nested, str) and nested:
            return nested
        if isinstance(nested, dict):
            for key in ("translatedText", "translation", "translated_text"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    return value
        return None


# @trace -> class:ChatController, UC-1, REQ-1, CON-1, CON-2
# @trace -> class:ChatController, UC-4, REQ-4, UC-5, REQ-5, NFR-2
# @trace -> REQ-9, REQ-2, D-24, component:Storage
# @trace -> REQ-12, UC-8
# @trace -> UC-6, REQ-7
# @trace -> UC-3, REQ-3, UC-7, REQ-6, REQ-8
# @trace -> REQ-11, REQ-10
# @trace -> UC-2
# @trace -> NFR-1, CON-3, node:AppServer, component:ChatService
# @trace -> component:ChatUi
# @trace -> CON-2
# @trace -> REQ-5
# @trace -> REQ-1
# @trace -> REQ-3
# @trace -> REQ-4
# @trace -> REQ-7
# @trace -> REQ-6
# @trace -> REQ-8
# @trace -> REQ-10
# @trace -> NFR-2
# @trace -> REQ-12
# @trace -> CON-1
# @trace -> UC-4
# @trace -> UC-5
# @trace -> UC-7
# @trace -> UC-1
# @trace -> D-25
# @trace -> D-32
# @trace -> D-27
# @trace -> D-34
# @trace -> class:TranslationClient
# @trace -> class:TranslationService
# @trace -> class:ChatController
# @trace -> class:UserRepository
# @trace -> class:GroupRepository
# @trace -> class:MessageRepository
# @trace -> class:RealtimeHub
# @trace -> component:Translation
# @trace -> component:Realtime
# @trace -> component:Domain
# @trace -> component:TranslationProvider
# @trace -> node:TranslationProvider
# @trace -> node:Browser
# @trace -> D-26
# @trace -> D-29
# @trace -> D-30
# @trace -> D-31
# @trace -> D-33
# @trace -> D-35
# @trace -> D-28
# @trace -> D-23
# @trace -> D-22
# @trace -> D-19
# @trace -> D-17
# @trace -> D-18
# @trace -> D-20
# @trace -> D-21
# @trace -> D-14
# @trace -> D-15
# @trace -> D-16
# @trace -> D-12
# @trace -> D-13
# @trace -> D-11
# @trace -> D-10
# @trace -> D-9
# @trace -> D-8
# @trace -> D-7
# @trace -> D-6
# @trace -> D-5
# @trace -> D-4
# @trace -> D-3
# @trace -> D-2
# @trace -> D-1
def build_controller(database_path: str | None = None) -> ChatController:
    """Build the application controller with configured storage and services.

    The database path comes from the explicit argument or from the
    CHAT_DATABASE_PATH configuration value; the translation endpoint and
    credentials come from configuration and stay on the server. Users, groups
    and messages all use this one database file, so a restarted application
    resolves the same stored session and the same stored history. Nothing is
    touched until the application starts and calls this function.
    """
    resolved_path = database_path or os.environ.get("CHAT_DATABASE_PATH", DEFAULT_DATABASE_PATH)
    directory = os.path.dirname(resolved_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    user_repository = UserRepository(resolved_path)
    group_repository = GroupRepository(resolved_path)
    message_repository = MessageRepository(resolved_path)
    translation_provider: TranslationProvider = TranslationClient(
        os.environ.get("TRANSLATION_API_ENDPOINT", ""),
        os.environ.get("TRANSLATION_API_KEY", ""),
        DEFAULT_TIMEOUT_SECONDS,
    )
    translation_service = TranslationService(translation_provider)
    realtime_hub = RealtimeHub()
    return ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
        list(DEFAULT_SUPPORTED_LANGUAGES),
    )
