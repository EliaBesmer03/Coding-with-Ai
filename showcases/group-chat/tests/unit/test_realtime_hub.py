from __future__ import annotations

import group_chat.realtime.hub as hub_module
from group_chat.domain.entities import Message
from group_chat.realtime.hub import RealtimeHub


class RecordingQueue:
    """Deterministic queue stand-in that records published messages."""

    def __init__(self) -> None:
        self.messages: list[Message] = []

    def put_nowait(self, message: Message) -> None:
        self.messages.append(message)


class FakeAsyncio:
    """Minimal synchronous replacement for the asyncio surface RealtimeHub uses."""

    def __init__(self) -> None:
        self.queues: list[RecordingQueue] = []

    def Queue(self) -> RecordingQueue:
        queue = RecordingQueue()
        self.queues.append(queue)
        return queue

    def get_running_loop(self) -> None:
        raise RuntimeError("no running event loop in this unit test")


# @trace -> D-11, D-19, D-26, REQ-7, UC-6, class:RealtimeHub
def test_publish_delivers_to_subscribers_of_the_group(monkeypatch):
    # arrange
    fake_asyncio = FakeAsyncio()
    monkeypatch.setattr(hub_module, "asyncio", fake_asyncio)
    hub = RealtimeHub()
    hub.subscribe(5, 1)
    user_one_queue = fake_asyncio.queues[0]
    hub.subscribe(5, 2)
    user_two_queue = fake_asyncio.queues[1]
    hub.subscribe(6, 3)
    user_three_queue = fake_asyncio.queues[2]
    message = Message(
        group_id=5,
        sender_id=1,
        sender_name="Alice",
        source_language="en",
        text="Hello group five",
    )

    # act
    hub.publish(message)

    # assert
    assert user_one_queue.messages == [message]
    assert user_two_queue.messages == [message]
    assert user_three_queue.messages == []


# @trace -> D-19, D-26, REQ-4, REQ-7, UC-6
def test_publish_to_group_without_subscribers_delivers_nothing(monkeypatch):
    # arrange
    fake_asyncio = FakeAsyncio()
    monkeypatch.setattr(hub_module, "asyncio", fake_asyncio)
    hub = RealtimeHub()
    hub.subscribe(5, 1)
    user_one_queue = fake_asyncio.queues[0]
    message = Message(
        group_id=9,
        sender_id=1,
        sender_name="Alice",
        source_language="en",
        text="Hello group nine",
    )

    # act
    hub.publish(message)

    # assert
    assert user_one_queue.messages == []


# @trace -> D-35, REQ-12, UC-8, sequence:leave-group
def test_unsubscribe_stops_delivery(monkeypatch):
    # arrange
    fake_asyncio = FakeAsyncio()
    monkeypatch.setattr(hub_module, "asyncio", fake_asyncio)
    hub = RealtimeHub()
    hub.subscribe(5, 1)
    user_one_queue = fake_asyncio.queues[0]
    hub.subscribe(5, 2)
    user_two_queue = fake_asyncio.queues[1]
    hub.unsubscribe(5, 1)
    message = Message(
        group_id=5,
        sender_id=2,
        sender_name="Bob",
        source_language="en",
        text="After leaving",
    )

    # act
    hub.publish(message)

    # assert
    assert user_one_queue.messages == []
    assert user_two_queue.messages == [message]
