'''Tests for group creation, listing, opening and leaving.'''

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


class _StubTranslationProvider(TranslationProvider):
    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        return text


class _FakeClock:
    def __init__(self, timestamps: list[datetime]) -> None:
        self._timestamps = list(timestamps)
        self._index = 0

    def now(self, tz=None) -> datetime:
        value = self._timestamps[self._index]
        self._index += 1
        return value

    @staticmethod
    def fromisoformat(text: str) -> datetime:
        return datetime.fromisoformat(text)


class _RecordingRealtimeHub:
    def __init__(self) -> None:
        self.subscribers: dict[int, set[int]] = {}
        self.deliveries: list[tuple[int, int, Message]] = []

    def subscribe(self, group_id: int, user_id: int) -> None:
        self.subscribers.setdefault(group_id, set()).add(user_id)

    def unsubscribe(self, group_id: int, user_id: int) -> None:
        users = self.subscribers.get(group_id)
        if users is not None:
            users.discard(user_id)

    def publish(self, message: Message) -> None:
        group_id = message.group_id
        for user_id in self.subscribers.get(group_id, set()):
            self.deliveries.append((group_id, user_id, message))


def _build_chat(tmp_path, hub=None):
    user_repository = UserRepository(str(tmp_path / 'users.db'))
    group_repository = GroupRepository(str(tmp_path / 'groups.db'))
    message_repository = MessageRepository(str(tmp_path / 'messages.db'))
    translation_service = TranslationService(_StubTranslationProvider())
    realtime_hub = hub if hub is not None else RealtimeHub()
    controller = ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
    )
    return controller, user_repository, group_repository, message_repository, realtime_hub


@pytest.fixture
def deterministic_clock(monkeypatch):
    timestamps = [
        datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc),
        datetime(2024, 1, 1, 12, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 1, 12, 2, tzinfo=timezone.utc),
    ]
    monkeypatch.setattr(repositories, 'datetime', _FakeClock(timestamps))
    return timestamps


# @trace -> D-16, D-31, REQ-3, UC-3, sequence:create-group
def test_create_group_rejects_blank_name(tmp_path):
    controller, _, group_repository, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    groups_before = group_repository.list_all()
    assert groups_before == []

    first_result = controller.create_group(user.id, '   ')
    second_result = controller.create_group(user.id, '\t\n')

    assert first_result is None
    assert second_result is None
    assert group_repository.list_all() == []
    assert [group.name for group in controller.list_groups(user.id)] == []


# @trace -> D-16, D-31, REQ-3, UC-3, sequence:create-group
def test_create_group_rejects_name_over_50_chars(tmp_path):
    controller, _, group_repository, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    name_51 = 'a' * 51
    name_50 = 'b' * 50

    rejected = controller.create_group(user.id, name_51)

    assert rejected is None
    assert [group.name for group in group_repository.list_all()] == []

    accepted = controller.create_group(user.id, name_50)

    assert accepted is not None
    assert accepted.name == name_50
    assert len(accepted.name) == 50
    assert [group.name for group in controller.list_groups(user.id)] == [name_50]


# @trace -> D-16, D-7, REQ-3, UC-3, class:ChatController, sequence:create-group
def test_create_group_returns_group_and_empty_history(tmp_path):
    controller, _, group_repository, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None

    created = controller.create_group(user.id, 'Team')

    assert created is not None
    assert created.name == 'Team'
    stored = group_repository.get(created.id)
    assert stored is not None
    assert stored.name == 'Team'
    assert [group.name for group in controller.list_groups(user.id)] == ['Team']
    assert controller.open_group(user.id, created.id) == []


# @trace -> D-35, REQ-12, UC-8, class:RealtimeHub, sequence:leave-group
def test_leave_group_marks_left_and_unsubscribes(tmp_path):
    hub = _RecordingRealtimeHub()
    controller, _, _, _, _ = _build_chat(tmp_path, hub=hub)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    group = controller.create_group(user.id, 'Team')
    assert group is not None
    controller.subscribe(group.id, user.id)
    before = controller.send_message(user.id, group.id, 'before')
    assert before is not None
    assert len(hub.deliveries) == 1

    left = controller.leave_group(user.id, group.id)

    assert left is True
    stored_user = controller.resume_session(user.id)
    assert stored_user is not None
    assert group.id in stored_user.left_group_ids
    other = controller.sign_up('Bob', 'en')
    assert other is not None
    after = controller.send_message(other.id, group.id, 'after')
    assert after is not None
    assert len(hub.deliveries) == 1
    assert hub.deliveries[0][2].text == 'before'


# @trace -> D-35, REQ-12, UC-8, sequence:leave-group
def test_leave_group_of_unlisted_group_returns_false(tmp_path):
    controller, _, group_repository, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    alpha = controller.create_group(user.id, 'Alpha')
    beta = controller.create_group(user.id, 'Beta')
    assert alpha is not None
    assert beta is not None
    first_leave = controller.leave_group(user.id, alpha.id)
    assert first_leave is True
    after_first = controller.resume_session(user.id)
    assert after_first is not None
    assert after_first.left_group_ids == {alpha.id}

    repeated = controller.leave_group(user.id, alpha.id)
    missing = controller.leave_group(user.id, 999999)

    assert repeated is False
    assert missing is False
    after_repeat = controller.resume_session(user.id)
    assert after_repeat is not None
    assert after_repeat.left_group_ids == {alpha.id}
    assert [group.name for group in controller.list_groups(user.id)] == ['Beta']
    stored_alpha = group_repository.get(alpha.id)
    stored_beta = group_repository.get(beta.id)
    assert stored_alpha is not None
    assert stored_alpha.name == 'Alpha'
    assert stored_beta is not None
    assert stored_beta.name == 'Beta'


# @trace -> D-12, D-33, D-35, REQ-11, REQ-12, REQ-4, UC-4, UC-8, sequence:leave-group
def test_list_groups_excludes_left_groups(tmp_path):
    controller, user_repository, _, _, _ = _build_chat(tmp_path)
    user_a = controller.sign_up('Anna', 'en')
    user_b = controller.sign_up('Bob', 'en')
    assert user_a is not None
    assert user_b is not None
    alpha = controller.create_group(user_a.id, 'Alpha')
    beta = controller.create_group(user_a.id, 'Beta')
    assert alpha is not None
    assert beta is not None

    user_repository.mark_left(user_a.id, alpha.id)

    assert [group.name for group in controller.list_groups(user_a.id)] == ['Beta']
    assert [group.name for group in controller.list_groups(user_b.id)] == ['Alpha', 'Beta']


# @trace -> D-12, REQ-11, UC-4, sequence:open-group
def test_list_groups_lists_all_groups_for_new_user(tmp_path):
    controller, _, _, _, _ = _build_chat(tmp_path)
    user_a = controller.sign_up('Anna', 'en')
    user_b = controller.sign_up('Bob', 'en')
    user_c = controller.sign_up('Cara', 'en')
    assert user_a is not None
    assert user_b is not None
    assert user_c is not None
    group_a = controller.create_group(user_a.id, 'Alpha')
    group_b = controller.create_group(user_b.id, 'Beta')
    assert group_a is not None
    assert group_b is not None

    groups = controller.list_groups(user_c.id)

    assert [group.name for group in groups] == ['Alpha', 'Beta']


# @trace -> D-12, D-35, REQ-12, REQ-4, UC-4, UC-8, sequence:open-group
def test_open_group_refuses_group_the_user_left(tmp_path):
    controller, _, _, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    group = controller.create_group(user.id, 'Team')
    assert group is not None
    sent = controller.send_message(user.id, group.id, 'before')
    assert sent is not None
    left = controller.leave_group(user.id, group.id)
    assert left is True

    assert controller.open_group(user.id, group.id) is None

    other = controller.sign_up('Bob', 'en')
    assert other is not None
    new_message = controller.send_message(other.id, group.id, 'after')
    assert new_message is not None
    assert controller.open_group(user.id, group.id) is None


# @trace -> D-13, D-30, D-5, REQ-4, REQ-9, UC-4, sequence:open-group
def test_open_group_returns_chronological_history(tmp_path, deterministic_clock):
    controller, _, _, _, _ = _build_chat(tmp_path)
    user = controller.sign_up('Anna', 'en')
    assert user is not None
    group = controller.create_group(user.id, 'Team')
    assert group is not None
    first = controller.send_message(user.id, group.id, 'first')
    second = controller.send_message(user.id, group.id, 'second')
    third = controller.send_message(user.id, group.id, 'third')
    assert first is not None
    assert second is not None
    assert third is not None

    history = controller.open_group(user.id, group.id)

    assert history is not None
    assert [message.text for message in history] == ['first', 'second', 'third']
    assert [message.sender_name for message in history] == ['Anna', 'Anna', 'Anna']
    assert [message.created_at for message in history] == [
        datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc),
        datetime(2024, 1, 1, 12, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 1, 12, 2, tzinfo=timezone.utc),
    ]
    assert len(history) == 3
