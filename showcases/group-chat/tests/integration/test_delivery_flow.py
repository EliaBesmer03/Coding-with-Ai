from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading

import pytest

import group_chat.realtime.hub as hub_module
import group_chat.storage.repositories as repositories
from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.domain.entities import Message
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.current = start

    def advance(self, seconds: float) -> None:
        self.current = self.current + timedelta(seconds=seconds)


class FakeDateTimeFactory:
    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock

    def now(self, tz=None):
        return self._clock.current

    @staticmethod
    def fromisoformat(value: str):
        return datetime.fromisoformat(value)


class RecordingQueue:
    def __init__(self, clock: FakeClock | None = None) -> None:
        self._clock = clock
        self._items: list[tuple[Message, datetime | None]] = []
        self._lock = threading.Lock()

    def put_nowait(self, message: Message) -> None:
        with self._lock:
            delivered_at = self._clock.current if self._clock is not None else None
            self._items.append((message, delivered_at))

    def messages(self) -> list[Message]:
        with self._lock:
            return [message for message, _ in self._items]

    def deliveries(self) -> list[tuple[Message, datetime | None]]:
        with self._lock:
            return list(self._items)


class RecordingQueueFactory:
    def __init__(self) -> None:
        self.created: list[RecordingQueue] = []
        self.clock: FakeClock | None = None

    def __call__(self, *args, **kwargs) -> RecordingQueue:
        queue = RecordingQueue(self.clock)
        self.created.append(queue)
        return queue


class StubTranslationProvider(TranslationProvider):
    def __init__(
        self,
        clock: FakeClock | None = None,
        delay_seconds: float = 0.0,
        translated_text: str = 'translated',
    ) -> None:
        self.clock = clock
        self.delay_seconds = delay_seconds
        self.translated_text = translated_text
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str | None:
        self.calls.append((text, source_language, target_language))
        if self.clock is not None:
            self.clock.advance(self.delay_seconds)
        return self.translated_text


@pytest.fixture
def fake_clock(monkeypatch):
    clock = FakeClock(datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(repositories, 'datetime', FakeDateTimeFactory(clock))
    return clock


@pytest.fixture
def queue_factory(monkeypatch):
    factory = RecordingQueueFactory()
    monkeypatch.setattr(hub_module.asyncio, 'Queue', factory)
    return factory


def subscribe_with_queue(controller, queue_factory, group_id, user_id, deliveries):
    before = len(queue_factory.created)
    controller.subscribe(group_id, user_id)
    assert len(queue_factory.created) == before + 1
    deliveries[(group_id, user_id)] = queue_factory.created[-1]


def build_chat(db_path: str, provider: TranslationProvider | None = None):
    user_repository = UserRepository(db_path)
    group_repository = GroupRepository(db_path)
    message_repository = MessageRepository(db_path)
    translation_service = TranslationService(provider or StubTranslationProvider())
    realtime_hub = RealtimeHub()
    controller = ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
    )
    return controller, user_repository, group_repository, message_repository, realtime_hub


# @trace -> D-23, D-24, D-30, NFR-2, REQ-4, REQ-9, UC-4, class:MessageRepository
def test_large_history_loads_within_budget(fake_clock, tmp_path):
    # Arrange
    db_path = str(tmp_path / 'large_history.db')
    controller, _, _, message_repository, _ = build_chat(db_path)
    reader = controller.sign_up('Reader', 'en')
    assert reader is not None
    group_ids = []
    for name in ['Alpha', 'Beta', 'Gamma', 'Delta']:
        group = controller.create_group(reader.id, name)
        assert group is not None
        group_ids.append(group.id)
    expected_by_group = {group_id: [] for group_id in group_ids}
    counts = [4000, 2000, 2000, 2000]
    for group_id, count in zip(group_ids, counts):
        for index in range(count):
            text = f'message {group_id}-{index}'
            message_repository.add(
                Message(group_id, reader.id, 'Reader', 'en', text)
            )
            expected_by_group[group_id].append(text)
            fake_clock.advance(0.001)
    largest_group_id = group_ids[0]
    expected_texts = expected_by_group[largest_group_id]
    # Act
    started = fake_clock.current
    history = controller.open_group(reader.id, largest_group_id)
    elapsed_seconds = (fake_clock.current - started).total_seconds()
    # Assert
    assert history is not None
    assert len(history) == 4000
    assert [message.text for message in history] == expected_texts
    assert elapsed_seconds <= 3.0


# @trace -> D-11, D-17, D-18, D-19, D-26, REQ-7, UC-6, sequence:receive-new-messages-live
def test_live_delivery_reaches_all_open_readers_once(fake_clock, tmp_path, queue_factory):
    # Arrange
    db_path = str(tmp_path / 'live.db')
    provider = StubTranslationProvider()
    controller, _, _, _, hub = build_chat(db_path, provider)
    user_a = controller.sign_up('Alice', 'en')
    user_b = controller.sign_up('Bob', 'de')
    assert user_a is not None
    assert user_b is not None
    group = controller.create_group(user_a.id, 'Team')
    assert group is not None
    deliveries = {}
    subscribe_with_queue(controller, queue_factory, group.id, user_a.id, deliveries)
    subscribe_with_queue(controller, queue_factory, group.id, user_b.id, deliveries)
    # Act
    stored = controller.send_message(user_a.id, group.id, 'hello')
    # Assert
    assert stored is not None
    assert len(hub.broadcasts) == 1
    assert hub.broadcasts[0].id == stored.id
    for user in (user_a, user_b):
        messages = deliveries[(group.id, user.id)].messages()
        assert len(messages) == 1
        assert messages[0].id == stored.id
        assert messages[0].text == 'hello'
        assert messages[0].group_id == group.id


# @trace -> D-11, D-17, D-30, NFR-2, REQ-5, REQ-7, UC-5, UC-6, component:Realtime
def test_many_users_and_groups_deliver_exactly_once(fake_clock, tmp_path, queue_factory):
    # Arrange
    db_path = str(tmp_path / 'many.db')
    controller, _, _, _, hub = build_chat(db_path)
    users = []
    for index in range(50):
        user = controller.sign_up(f'User{index:02d}', 'en')
        assert user is not None
        users.append(user)
    groups = []
    for index in range(20):
        group = controller.create_group(users[index].id, f'Group{index:02d}')
        assert group is not None
        groups.append(group)
    deliveries = {}
    for index, user in enumerate(users):
        subscribe_with_queue(
            controller,
            queue_factory,
            groups[index % 20].id,
            user.id,
            deliveries,
        )
    planned = []
    for index, user in enumerate(users):
        planned.append((user, groups[index % 20], f'note {index}'))
    # Act
    with ThreadPoolExecutor(max_workers=50) as executor:
        futures = [
            executor.submit(controller.send_message, user.id, group.id, text)
            for user, group, text in planned
        ]
        stored_messages = [future.result() for future in futures]
    # Assert
    assert all(message is not None for message in stored_messages)
    messages = [message for message in stored_messages if message is not None]
    assert len(messages) == 50
    assert len({message.id for message in messages}) == 50
    assert sorted(message.text for message in messages) == sorted(
        text for _, _, text in planned
    )
    stored_by_group = {group.id: [] for group in groups}
    for message in messages:
        stored_by_group[message.group_id].append(message.id)
    for (group_id, _), queue in deliveries.items():
        delivered = queue.messages()
        expected_ids = stored_by_group[group_id]
        assert len(delivered) == len(expected_ids)
        assert Counter(message.id for message in delivered) == Counter(expected_ids)
    subscriber_count = Counter(group_id for group_id, _ in deliveries)
    expected_total = sum(
        len(stored_by_group[group.id]) * subscriber_count[group.id]
        for group in groups
    )
    actual_total = sum(len(queue.messages()) for queue in deliveries.values())
    assert actual_total == expected_total
    assert len(hub.broadcasts) == 50


# @trace -> D-20, D-26, D-29, REQ-7, REQ-8, UC-6, UC-7, sequence:receive-new-messages-live
def test_original_text_delivered_within_two_seconds(fake_clock, tmp_path, queue_factory):
    # Arrange
    db_path = str(tmp_path / 'timing.db')
    provider = StubTranslationProvider(clock=fake_clock, delay_seconds=4.0)
    controller, _, _, _, hub = build_chat(db_path, provider)
    user_a = controller.sign_up('Alice', 'en')
    user_b = controller.sign_up('Bob', 'de')
    assert user_a is not None
    assert user_b is not None
    group = controller.create_group(user_a.id, 'Team')
    assert group is not None
    queue_factory.clock = fake_clock
    deliveries = {}
    subscribe_with_queue(controller, queue_factory, group.id, user_b.id, deliveries)
    texts = [f'original {index}' for index in range(20)]
    delivery_durations = []
    # Act
    for index, text in enumerate(texts):
        before = fake_clock.current
        stored = controller.send_message(user_a.id, group.id, text)
        assert stored is not None
        delivered = deliveries[(group.id, user_b.id)].deliveries()
        assert len(delivered) == index + 1
        delivered_message, delivered_at = delivered[-1]
        assert delivered_message.id == stored.id
        assert delivered_at is not None
        delivery_durations.append((delivered_at - before).total_seconds())
    # Assert
    assert [message.text for message in deliveries[(group.id, user_b.id)].messages()] == texts
    within_target = [duration for duration in delivery_durations if duration <= 2.0]
    assert len(within_target) >= 19
    assert provider.calls == []


# @trace -> D-14, D-30, NFR-2, REQ-7, REQ-9, UC-4, UC-5, UC-6, sequence:send-message
def test_simultaneous_messages_persist_and_shown_once(fake_clock, tmp_path, queue_factory):
    # Arrange
    db_path = str(tmp_path / 'same_second.db')
    controller, _, _, _, hub = build_chat(db_path)
    user_a = controller.sign_up('Alice', 'en')
    user_b = controller.sign_up('Bob', 'en')
    assert user_a is not None
    assert user_b is not None
    group = controller.create_group(user_a.id, 'Team')
    assert group is not None
    deliveries = {}
    subscribe_with_queue(controller, queue_factory, group.id, user_a.id, deliveries)
    subscribe_with_queue(controller, queue_factory, group.id, user_b.id, deliveries)
    # Act
    first = controller.send_message(user_a.id, group.id, 'first message')
    second = controller.send_message(user_b.id, group.id, 'second message')
    history = controller.open_group(user_a.id, group.id)
    # Assert
    assert first is not None
    assert second is not None
    assert first.created_at == second.created_at
    assert first.id < second.id
    assert history is not None
    assert [message.text for message in history] == ['first message', 'second message']
    assert [message.id for message in history] == [first.id, second.id]
    for user in (user_a, user_b):
        delivered = deliveries[(group.id, user.id)].messages()
        assert [message.id for message in delivered] == [first.id, second.id]
        assert [message.text for message in delivered] == ['first message', 'second message']
    assert len(hub.broadcasts) == 2
