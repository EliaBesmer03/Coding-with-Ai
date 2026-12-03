"""Application controller: sign-up, session resume, groups, messages, translation and live delivery."""

from __future__ import annotations

from group_chat.domain.entities import Group, Message
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.service import TranslationService

from group_chat.chat_service.user import User
from group_chat.chat_service.user_repository import UserRepository

DEFAULT_SUPPORTED_LANGUAGES: list[str] = ["de", "en", "fr", "es", "it"]

MAX_NAME_LENGTH: int = 50
MAX_MESSAGE_LENGTH: int = 2000


# @trace -> class:ChatController, UC-1, REQ-1, UC-2, REQ-2, UC-3, REQ-3, UC-4, REQ-4, REQ-9, UC-5, REQ-5, UC-6, REQ-7, UC-7, REQ-6, REQ-8, UC-8, REQ-12
class ChatController:
    """Entry point for sign-up, session resume, groups and messages.

    Validates input before any repository call, stores a message first and
    publishes it afterwards, and orchestrates automatic translation from the
    sender's stored language into the reader's stored language.
    """

    def __init__(
        self,
        user_repository: UserRepository,
        group_repository: GroupRepository,
        message_repository: MessageRepository,
        translation_service: TranslationService,
        realtime_hub: RealtimeHub,
        supported_languages: list[str] | None = None,
    ) -> None:
        self.__user_repository: UserRepository = user_repository
        self.__group_repository: GroupRepository = group_repository
        self.__message_repository: MessageRepository = message_repository
        self.__translation_service: TranslationService = translation_service
        self.__realtime_hub: RealtimeHub = realtime_hub
        if supported_languages is None:
            self.__supported_languages: list[str] = list(DEFAULT_SUPPORTED_LANGUAGES)
        else:
            self.__supported_languages: list[str] = list(supported_languages)

    # @trace -> class:ChatController, UC-1, REQ-1
    # @trace -> REQ-10
    def sign_up(self, name: str, language: str) -> User | None:
        """Create a user when the name is 1-50 characters and the language is offered."""
        cleaned_name = name.strip() if isinstance(name, str) else ""
        if not cleaned_name or len(cleaned_name) > MAX_NAME_LENGTH:
            return None
        if not language or language not in self.__supported_languages:
            return None
        user = User(cleaned_name, language)
        return self.__user_repository.add(user)

    # @trace -> class:ChatController, UC-2, REQ-2
    # @trace -> REQ-10, REQ-11, REQ-12, REQ-4, REQ-9, UC-4, UC-8
    def resume_session(self, user_id: int) -> User | None:
        """Return the stored user for the browser-held id, or None when unknown."""
        return self.__user_repository.get(user_id)

    # @trace -> class:ChatController, UC-3, REQ-3
    def create_group(self, user_id: int, name: str) -> Group | None:
        """Create a group when the name is 1-50 characters."""
        cleaned_name = name.strip() if isinstance(name, str) else ""
        if not cleaned_name or len(cleaned_name) > MAX_NAME_LENGTH:
            return None
        group = Group(cleaned_name)
        return self.__group_repository.add(group)

    # @trace -> class:ChatController, UC-4, REQ-4, REQ-9, REQ-11, REQ-12
    # @trace -> REQ-10, REQ-2, UC-2, UC-8
    def list_groups(self, user_id: int) -> list[Group]:
        """List the groups shown to the user, excluding groups they have left."""
        user = self.__user_repository.get(user_id)
        if user is None:
            return []
        groups = self.__group_repository.list_all()
        visible = [group for group in groups if group.id not in user.left_group_ids]
        return sorted(visible, key=lambda group: group.name)

    # @trace -> class:ChatController, UC-4, REQ-4, REQ-9, REQ-12
    # @trace -> REQ-10, REQ-11, REQ-2, UC-2, UC-8
    def open_group(self, user_id: int, group_id: int) -> list[Message] | None:
        """Load the stored history of a group the user has not left.

        The messages are returned in their original text immediately so the
        conversation view stays usable while translations are pending.
        """
        user = self.__user_repository.get(user_id)
        if user is None:
            return None
        if group_id in user.left_group_ids:
            return None
        return self.__message_repository.list_by_group(group_id)

    # @trace -> class:ChatController, UC-5, REQ-5
    # @trace -> REQ-2, REQ-7, UC-2, UC-6
    # @trace -> REQ-10, REQ-11, REQ-12, REQ-4, REQ-9, UC-4, UC-8
    def send_message(self, user_id: int, group_id: int, text: str) -> Message | None:
        """Store a message with sender name, source language and server timestamp, then publish it."""
        cleaned_text = text.strip() if isinstance(text, str) else ""
        if not cleaned_text or len(cleaned_text) > MAX_MESSAGE_LENGTH:
            return None
        user = self.__user_repository.get(user_id)
        if user is None:
            return None
        message = Message(group_id, user.id, user.name, user.language, cleaned_text)
        stored = self.__message_repository.add(message)
        self.__realtime_hub.publish(stored)
        return stored

    # @trace -> class:ChatController, UC-7, REQ-6, REQ-8
    # @trace -> REQ-2, REQ-4, REQ-7, REQ-9, UC-2, UC-4, UC-6
    # @trace -> REQ-10, REQ-11, REQ-12, UC-8
    def translate_message(self, message_id: int, reader_id: int) -> str | None:
        """Translate a stored message into the reader's sign-up language.

        Returns None when the translation is unavailable, so the already
        displayed original text stays visible.
        """
        reader = self.__user_repository.get(reader_id)
        if reader is None:
            return None
        message = self.__find_message(message_id)
        if message is None:
            return None
        return self.__translation_service.translate_message(message, reader.language)

    # @trace -> class:ChatController, UC-6, REQ-7
    # @trace -> REQ-4, REQ-9, UC-4
    # @trace -> REQ-11
    def subscribe(self, group_id: int, user_id: int) -> None:
        """Subscribe the reader to live messages of the open group."""
        self.__realtime_hub.subscribe(group_id, user_id)

    # @trace -> class:ChatController, UC-6, REQ-7
    # @trace -> REQ-12, UC-8
    def unsubscribe(self, group_id: int, user_id: int) -> None:
        """Unsubscribe the reader when the conversation view is left."""
        self.__realtime_hub.unsubscribe(group_id, user_id)

    # @trace -> class:ChatController, UC-8, REQ-12
    # @trace -> REQ-10, REQ-11, REQ-2, REQ-4, REQ-9, UC-2, UC-4
    def leave_group(self, user_id: int, group_id: int) -> bool:
        """Record that the user left the group and stop live delivery for that user."""
        user = self.__user_repository.get(user_id)
        if user is None:
            return False
        if group_id in user.left_group_ids:
            return False
        if self.__group_repository.get(group_id) is None:
            return False
        updated = self.__user_repository.mark_left(user_id, group_id)
        if updated is None:
            return False
        self.unsubscribe(group_id, user_id)
        return True

    # @trace -> REQ-4, REQ-9, UC-4
    # @trace -> REQ-11
    def __find_message(self, message_id: int) -> Message | None:
        """Find a stored message by its server id across the stored groups."""
        for group in self.__group_repository.list_all():
            for message in self.__message_repository.list_by_group(group.id):
                if message.id == message_id:
                    return message
        return None
