"""Integration tests for automatic translation flows through ChatController."""

from __future__ import annotations

from pathlib import Path

import pytest

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class FakeClock:
    """Deterministic clock advanced only by the test or a stub provider."""

    def __init__(self) -> None:
        self.now = 0.0

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


class MappingTranslationProvider(TranslationProvider):
    """Provider stub that returns configured translations and can advance the fake clock."""

    def __init__(
        self,
        mapping: dict[tuple[str, str, str], str | None],
        clock: FakeClock | None = None,
        delay: float = 0.0,
    ) -> None:
        self.mapping = mapping
        self.clock = clock
        self.delay = delay
        self.calls: list[tuple[str, str, str]] = []

    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        self.calls.append((text, source_language, target_language))
        if self.clock is not None and self.delay > 0.0:
            self.clock.advance(self.delay)
        return self.mapping.get((text, source_language, target_language))


def _build_controller(provider: TranslationProvider, tmp_path: Path) -> ChatController:
    user_repository = UserRepository(str(tmp_path / "users.db"))
    group_repository = GroupRepository(str(tmp_path / "groups.db"))
    message_repository = MessageRepository(str(tmp_path / "messages.db"))
    translation_service = TranslationService(provider)
    realtime_hub = RealtimeHub()
    return ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
    )


# @trace -> D-20, D-23, D-29, NFR-1, REQ-4, REQ-8, UC-4, UC-7, sequence:open-group
def test_conversation_usable_while_translation_pending(
    fake_clock: FakeClock, tmp_path: Path
) -> None:
    provider = MappingTranslationProvider(
        {
            ("Hallo", "de", "en"): "Hello",
            ("Danke", "de", "en"): "Thanks",
        },
        clock=fake_clock,
        delay=2.0,
    )
    controller = _build_controller(provider, tmp_path)

    sender = controller.sign_up("Anna", "de")
    reader = controller.sign_up("Bob", "en")
    assert sender is not None
    assert reader is not None

    group = controller.create_group(sender.id, "Team")
    assert group is not None
    first = controller.send_message(sender.id, group.id, "Hallo")
    second = controller.send_message(sender.id, group.id, "Danke")
    assert first is not None
    assert second is not None

    history = controller.open_group(reader.id, group.id)
    assert history is not None
    assert [message.text for message in history] == ["Hallo", "Danke"]
    assert provider.calls == []
    assert fake_clock.now == 0.0

    first_translation = controller.translate_message(first.id, reader.id)
    second_translation = controller.translate_message(second.id, reader.id)
    assert first_translation == "Hello"
    assert second_translation == "Thanks"

    reopened = controller.open_group(reader.id, group.id)
    assert reopened is not None
    assert len(reopened) == 2
    assert [message.id for message in reopened] == [first.id, second.id]
    assert [message.text for message in reopened] == ["Hallo", "Danke"]


# @trace -> D-2, D-21, D-22, REQ-6, UC-7, sequence:read-messages-in-own-language
def test_message_translated_into_each_readers_language(tmp_path: Path) -> None:
    provider = MappingTranslationProvider(
        {
            ("Hallo", "de", "de"): "Hallo",
            ("Hallo", "de", "en"): "Hello",
            ("Hallo", "de", "fr"): "Bonjour",
        }
    )
    controller = _build_controller(provider, tmp_path)

    sender = controller.sign_up("Greta", "de")
    english_reader = controller.sign_up("Eve", "en")
    french_reader = controller.sign_up("Fleur", "fr")
    assert sender is not None
    assert english_reader is not None
    assert french_reader is not None

    group = controller.create_group(sender.id, "Team")
    assert group is not None
    message = controller.send_message(sender.id, group.id, "Hallo")
    assert message is not None
    assert message.source_language == "de"

    sender_view = controller.open_group(sender.id, group.id)
    assert sender_view is not None
    assert [entry.text for entry in sender_view] == ["Hallo"]

    _ = controller.translate_message(message.id, sender.id)
    english_translation = controller.translate_message(message.id, english_reader.id)
    french_translation = controller.translate_message(message.id, french_reader.id)
    assert english_translation == "Hello"
    assert french_translation == "Bonjour"

    sender_view_after = controller.open_group(sender.id, group.id)
    assert sender_view_after is not None
    assert [entry.text for entry in sender_view_after] == ["Hallo"]


# @trace -> D-29, D-9, REQ-6, REQ-8, UC-7, sequence:read-messages-in-own-language
def test_original_text_kept_when_translation_fails(tmp_path: Path) -> None:
    provider = MappingTranslationProvider({})
    controller = _build_controller(provider, tmp_path)

    sender = controller.sign_up("Greta", "de")
    reader = controller.sign_up("Eve", "en")
    assert sender is not None
    assert reader is not None

    group = controller.create_group(sender.id, "Team")
    assert group is not None
    message = controller.send_message(sender.id, group.id, "Hallo")
    assert message is not None

    translation = controller.translate_message(message.id, reader.id)
    assert translation is None

    reopened = controller.open_group(reader.id, group.id)
    assert reopened is not None
    assert len(reopened) == 1
    assert reopened[0].id == message.id
    assert reopened[0].text == "Hallo"


# @trace -> D-23, D-9, NFR-1, REQ-6, UC-7, class:TranslationService
def test_translation_latency_within_target(
    fake_clock: FakeClock, tmp_path: Path
) -> None:
    provider = MappingTranslationProvider(
        {
            ("message 0", "de", "en"): "translated 0",
            ("message 1", "de", "en"): "translated 1",
            ("message 2", "de", "en"): "translated 2",
            ("message 3", "de", "en"): "translated 3",
            ("message 4", "de", "en"): "translated 4",
            ("message 5", "de", "en"): "translated 5",
            ("message 6", "de", "en"): "translated 6",
            ("message 7", "de", "en"): "translated 7",
            ("message 8", "de", "en"): "translated 8",
            ("message 9", "de", "en"): "translated 9",
        },
        clock=fake_clock,
        delay=2.5,
    )
    controller = _build_controller(provider, tmp_path)

    sender = controller.sign_up("Greta", "de")
    reader = controller.sign_up("Eve", "en")
    assert sender is not None
    assert reader is not None

    group = controller.create_group(sender.id, "Team")
    assert group is not None

    sent_messages = []
    for index in range(10):
        message = controller.send_message(sender.id, group.id, f"message {index}")
        assert message is not None
        sent_messages.append(message)
    assert len(sent_messages) == 10
    assert fake_clock.now == 0.0

    durations = []
    for message in sent_messages:
        request_started = fake_clock.now
        translation = controller.translate_message(message.id, reader.id)
        finished = fake_clock.now
        assert translation is not None
        durations.append(finished - request_started)

    assert len(durations) == 10
    within_three_seconds = sum(1 for duration in durations if duration <= 3.0)
    assert within_three_seconds >= 9
    assert all(duration <= 8.0 for duration in durations)
