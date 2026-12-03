from __future__ import annotations

from datetime import datetime, timezone

import pytest

import group_chat.storage.repositories as repositories
from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.domain.entities import Message
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


FIXED_TIMESTAMP = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class FrozenDateTime:
    @classmethod
    def now(cls, tz=None):
        return FIXED_TIMESTAMP


class ObservingRealtimeHub(RealtimeHub):
    def __init__(self) -> None:
        super().__init__()
        self.published_snapshots: list[tuple[Message, int, object]] = []

    def publish(self, message: Message) -> None:
        self.published_snapshots.append((message, message.id, message.created_at))
        super().publish(message)


class RecordingTranslationProvider(TranslationProvider):
    def __init__(self, result: str = "Bonjour") -> None:
        self.result = result
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str | None:
        self.calls.append((text, source_language, target_language))
        return self.result


class NoneTranslationProvider(TranslationProvider):
    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str | None:
        return None


@pytest.fixture
def frozen_datetime(monkeypatch):
    monkeypatch.setattr(repositories, "datetime", FrozenDateTime)


def build_controller(
    tmp_path,
    provider: TranslationProvider | None = None,
    hub: RealtimeHub | None = None,
):
    user_repository = UserRepository(str(tmp_path / "users.db"))
    group_repository = GroupRepository(str(tmp_path / "groups.db"))
    message_repository = MessageRepository(str(tmp_path / "messages.db"))
    if provider is None:
        provider = RecordingTranslationProvider()
    translation_service = TranslationService(provider)
    if hub is None:
        hub = RealtimeHub()
    controller = ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        hub,
    )
    return controller, hub, provider


# @trace -> D-11, D-17, REQ-5, REQ-7, UC-5, UC-6, sequence:receive-new-messages-live, sequence:send-message
def test_send_message_publishes_only_after_storage(tmp_path):
    hub = ObservingRealtimeHub()
    controller, _, _ = build_controller(tmp_path, hub=hub)
    user = controller.sign_up("Alice", "en")
    assert user is not None
    group = controller.create_group(user.id, "Team")
    assert group is not None
    controller.subscribe(group.id, user.id)

    sent = controller.send_message(user.id, group.id, "hi")

    assert sent is not None
    assert len(hub.published_snapshots) == 1
    published, published_id, published_created_at = hub.published_snapshots[0]
    assert published is sent
    assert published_id > 0
    assert published_created_at != 0.0
    assert sent.id == published_id
    history = controller.open_group(user.id, group.id)
    assert history is not None
    assert len(history) == 1
    assert history[0].id == published_id


# @trace -> D-16, D-31, REQ-5, UC-5, sequence:send-message
def test_send_message_rejects_blank_text(tmp_path):
    controller, hub, _ = build_controller(tmp_path)
    user = controller.sign_up("Alice", "en")
    assert user is not None
    group = controller.create_group(user.id, "Team")
    assert group is not None

    empty = controller.send_message(user.id, group.id, "")
    spaces = controller.send_message(user.id, group.id, "   ")
    whitespace = controller.send_message(user.id, group.id, "\n\t")

    assert empty is None
    assert spaces is None
    assert whitespace is None
    assert hub.broadcasts == []
    history = controller.open_group(user.id, group.id)
    assert history == []


# @trace -> D-16, D-31, REQ-5, UC-5, sequence:send-message
def test_send_message_rejects_text_over_2000_chars(tmp_path):
    controller, _, _ = build_controller(tmp_path)
    user = controller.sign_up("Alice", "en")
    assert user is not None
    group = controller.create_group(user.id, "Team")
    assert group is not None
    too_long = "a" * 2001
    accepted_text = "b" * 2000

    rejected = controller.send_message(user.id, group.id, too_long)

    assert rejected is None
    assert controller.open_group(user.id, group.id) == []

    accepted = controller.send_message(user.id, group.id, accepted_text)

    assert accepted is not None
    assert accepted.text == accepted_text
    history = controller.open_group(user.id, group.id)
    assert len(history) == 1
    assert history[0].text == accepted_text


# @trace -> D-22, D-8, REQ-5, REQ-6, UC-5, class:Message, sequence:send-message
def test_send_message_stores_sender_name_and_language(tmp_path, frozen_datetime):
    controller, _, _ = build_controller(tmp_path)
    user = controller.sign_up("Lena", "de")
    assert user is not None
    group = controller.create_group(user.id, "Team")
    assert group is not None

    message = controller.send_message(user.id, group.id, "Hallo zusammen")

    assert message is not None
    assert message.sender_name == "Lena"
    assert message.source_language == "de"
    assert message.text == "Hallo zusammen"
    assert message.created_at == FIXED_TIMESTAMP


# @trace -> D-9, REQ-8, UC-7, sequence:read-messages-in-own-language
def test_translate_message_returns_none_when_provider_fails(tmp_path):
    provider = NoneTranslationProvider()
    controller, _, _ = build_controller(tmp_path, provider)
    sender = controller.sign_up("Lena", "de")
    reader = controller.sign_up("Marie", "fr")
    assert sender is not None
    assert reader is not None
    group = controller.create_group(sender.id, "Team")
    assert group is not None
    message = controller.send_message(sender.id, group.id, "Hallo")
    assert message is not None

    translated = controller.translate_message(message.id, reader.id)

    assert translated is None
    history = controller.open_group(sender.id, group.id)
    assert len(history) == 1
    assert history[0].text == "Hallo"


# @trace -> D-21, D-22, REQ-6, UC-7, sequence:read-messages-in-own-language
def test_translate_message_uses_reader_signup_language(tmp_path):
    provider = RecordingTranslationProvider("Bonjour")
    controller, _, _ = build_controller(tmp_path, provider)
    sender = controller.sign_up("Lena", "de")
    reader = controller.sign_up("Marie", "fr")
    assert sender is not None
    assert reader is not None
    group = controller.create_group(sender.id, "Team")
    assert group is not None
    message = controller.send_message(sender.id, group.id, "Hallo zusammen")
    assert message is not None

    translated = controller.translate_message(message.id, reader.id)

    assert provider.calls == [("Hallo zusammen", "de", "fr")]
    assert translated == "Bonjour"
