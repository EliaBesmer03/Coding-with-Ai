from __future__ import annotations

import asyncio

import pytest

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class NullTranslationProvider(TranslationProvider):
    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        return None


class TrackingQueue(asyncio.Queue):
    last_created: "TrackingQueue | None" = None

    def __init__(self) -> None:
        super().__init__()
        self.deliveries: list = []
        TrackingQueue.last_created = self

    def put_nowait(self, item) -> None:
        self.deliveries.append(item)
        super().put_nowait(item)


class TrackingRealtimeHub(RealtimeHub):
    def __init__(self) -> None:
        super().__init__()
        self.queues: dict[tuple[int, int], TrackingQueue] = {}

    def subscribe(self, group_id: int, user_id: int) -> None:
        TrackingQueue.last_created = None
        super().subscribe(group_id, user_id)
        queue = TrackingQueue.last_created
        if queue is not None:
            self.queues[(group_id, user_id)] = queue

    def deliveries_for(self, group_id: int, user_id: int) -> list[str]:
        queue = self.queues.get((group_id, user_id))
        if queue is None:
            return []
        return [message.text for message in queue.deliveries]


def build_controller(db_path: str, hub: RealtimeHub | None = None) -> tuple[ChatController, RealtimeHub]:
    user_repository = UserRepository(db_path)
    group_repository = GroupRepository(db_path)
    message_repository = MessageRepository(db_path)
    translation_service = TranslationService(NullTranslationProvider())
    realtime_hub = hub if hub is not None else RealtimeHub()
    controller = ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
    )
    return controller, realtime_hub


def message_texts(messages: list) -> list[str]:
    return [message.text for message in messages]


@pytest.fixture
def controller(tmp_path):
    db_path = str(tmp_path / "chat.db")
    return build_controller(db_path)


# @trace -> D-12, D-35, REQ-10, REQ-11, REQ-12, UC-4, UC-6, UC-8, sequence:leave-group
def test_left_group_hides_group_and_stops_delivery_for_that_user_only(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setattr(asyncio, "Queue", TrackingQueue)
    db_path = str(tmp_path / "chat.db")
    hub = TrackingRealtimeHub()
    controller, _ = build_controller(db_path, hub)

    user_a = controller.sign_up("Sam", "en")
    user_b = controller.sign_up("Sam", "en")
    assert user_a is not None
    assert user_b is not None
    assert user_a.name == "Sam"
    assert user_b.name == "Sam"
    assert user_a.id != user_b.id

    group = controller.create_group(user_a.id, "Team")
    assert group is not None
    assert group.name == "Team"

    controller.subscribe(group.id, user_a.id)
    controller.subscribe(group.id, user_b.id)

    first_message = controller.send_message(user_a.id, group.id, "before leaving")
    assert first_message is not None
    assert first_message.text == "before leaving"

    # Act
    left = controller.leave_group(user_a.id, group.id)
    new_message = controller.send_message(user_b.id, group.id, "after leaving")

    # Assert
    assert left is True
    assert new_message is not None
    assert new_message.text == "after leaving"

    assert controller.list_groups(user_a.id) == []
    assert controller.open_group(user_a.id, group.id) is None

    groups_for_b = controller.list_groups(user_b.id)
    assert [group_item.name for group_item in groups_for_b] == ["Team"]

    history_for_b = controller.open_group(user_b.id, group.id)
    assert history_for_b is not None
    assert message_texts(history_for_b) == ["before leaving", "after leaving"]

    assert hub.deliveries_for(group.id, user_a.id) == ["before leaving"]
    assert hub.deliveries_for(group.id, user_b.id) == ["before leaving", "after leaving"]


# @trace -> D-12, D-35, REQ-12, REQ-3, REQ-4, REQ-5, REQ-7, UC-3, UC-4, UC-5, UC-6, UC-8, sequence:open-group
def test_regression_users_who_did_not_leave_keep_full_behaviour(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setattr(asyncio, "Queue", TrackingQueue)
    db_path = str(tmp_path / "chat.db")
    hub = TrackingRealtimeHub()
    controller, _ = build_controller(db_path, hub)

    user_a = controller.sign_up("Ann", "en")
    user_b = controller.sign_up("Bob", "en")
    user_c = controller.sign_up("Cara", "en")
    assert user_a is not None
    assert user_b is not None
    assert user_c is not None

    alpha = controller.create_group(user_a.id, "Alpha")
    beta = controller.create_group(user_b.id, "Beta")
    assert alpha is not None
    assert beta is not None

    controller.subscribe(alpha.id, user_b.id)
    controller.subscribe(alpha.id, user_c.id)

    # Act
    left = controller.leave_group(user_a.id, alpha.id)
    gamma = controller.create_group(user_b.id, "Gamma")
    sent = controller.send_message(user_b.id, alpha.id, "hello alpha")

    # Assert
    assert left is True
    assert gamma is not None
    assert gamma.name == "Gamma"
    assert sent is not None
    assert sent.text == "hello alpha"

    groups_for_b = controller.list_groups(user_b.id)
    assert [group_item.name for group_item in groups_for_b] == ["Alpha", "Beta", "Gamma"]

    groups_for_c = controller.list_groups(user_c.id)
    assert [group_item.name for group_item in groups_for_c] == ["Alpha", "Beta", "Gamma"]

    history_for_b = controller.open_group(user_b.id, alpha.id)
    assert history_for_b is not None
    assert message_texts(history_for_b) == ["hello alpha"]

    history_for_c = controller.open_group(user_c.id, alpha.id)
    assert history_for_c is not None
    assert message_texts(history_for_c) == ["hello alpha"]

    assert hub.deliveries_for(alpha.id, user_b.id) == ["hello alpha"]
    assert hub.deliveries_for(alpha.id, user_c.id) == ["hello alpha"]


# @trace -> D-23, D-24, REQ-1, REQ-3, REQ-5, REQ-9, UC-1, UC-3, UC-4, UC-5, sequence:open-group, sequence:send-message
def test_signup_to_group_message_history_flow(tmp_path):
    # Arrange
    db_path = str(tmp_path / "chat.db")
    controller, _ = build_controller(db_path)

    user = controller.sign_up("Alice", "en")
    assert user is not None
    assert user.name == "Alice"
    assert user.language == "en"

    # Act
    group = controller.create_group(user.id, "Chat")
    initial_history = controller.open_group(user.id, group.id)
    first = controller.send_message(user.id, group.id, "first")
    second = controller.send_message(user.id, group.id, "second")
    reopened_history = controller.open_group(user.id, group.id)

    # Assert
    assert group is not None
    assert group.name == "Chat"
    assert initial_history == []

    assert first is not None
    assert first.text == "first"
    assert first.sender_name == "Alice"

    assert second is not None
    assert second.text == "second"
    assert second.sender_name == "Alice"

    assert reopened_history is not None
    assert message_texts(reopened_history) == ["first", "second"]
    assert [message.sender_name for message in reopened_history] == ["Alice", "Alice"]
