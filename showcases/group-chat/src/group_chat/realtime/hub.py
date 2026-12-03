"""Subscription registry and live publication for open group conversations."""

from __future__ import annotations

import asyncio
import threading

from group_chat.domain.entities import Message


# @trace -> class:RealtimeHub, UC-4, REQ-4, REQ-9, NFR-2
# @trace -> class:RealtimeHub, UC-6, REQ-7, NFR-2
class RealtimeHub:
    """Maintains which users have which group open and publishes stored messages to them.

    Only users whose conversation view is open for a group are subscribed to that group, so
    no delivery happens for groups that are not currently being read. Each stored message is
    published exactly once, in the order it was stored (created_at then id), so every reader
    of the group observes the same fixed chronological order.
    """

    def __init__(self) -> None:
        self.__subscribers: dict[int, set[int]] = {}
        self.__queues: dict[tuple[int, int], asyncio.Queue[Message]] = {}
        self.__lock: threading.Lock = threading.Lock()
        # @trace -> class:RealtimeHub, UC-4, REQ-4, REQ-9, NFR-2
        # @trace -> class:RealtimeHub, UC-6, REQ-7, NFR-2
        self.broadcasts: list[Message] = []

    # @trace -> class:RealtimeHub, UC-4, REQ-4, REQ-9, NFR-2
    # @trace -> class:RealtimeHub, UC-6, REQ-7, NFR-2
    # @trace -> REQ-11
    def subscribe(self, group_id: int, user_id: int) -> None:
        """Register that ``user_id`` currently has the conversation view of ``group_id`` open."""
        with self.__lock:
            self.__subscribers.setdefault(group_id, set()).add(user_id)
            self.__queues.setdefault((group_id, user_id), asyncio.Queue())

    # @trace -> class:RealtimeHub, UC-4, REQ-4, REQ-9, NFR-2
    # @trace -> class:RealtimeHub, UC-6, REQ-7, NFR-2
    # @trace -> REQ-12, UC-8
    def unsubscribe(self, group_id: int, user_id: int) -> None:
        """Remove ``user_id`` from the subscribers of ``group_id`` when the view is left."""
        with self.__lock:
            users = self.__subscribers.get(group_id)
            if users is not None:
                users.discard(user_id)
                if not users:
                    del self.__subscribers[group_id]
            self.__queues.pop((group_id, user_id), None)

    # @trace -> class:RealtimeHub, UC-6, REQ-7, NFR-2
    # @trace -> REQ-5, UC-5
    def publish(self, message: Message) -> None:
        """Deliver a stored message once to every current subscriber of its group."""
        self.broadcasts.append(message)
        group_id = message.group_id
        with self.__lock:
            recipients = list(self.__subscribers.get(group_id, set()))
            queues: list[asyncio.Queue[Message]] = []
            for user_id in recipients:
                queue = self.__queues.get((group_id, user_id))
                if queue is not None:
                    queues.append(queue)
        for queue in queues:
            self.__deliver(queue, message)

    @staticmethod
    def __deliver(queue: asyncio.Queue[Message], message: Message) -> None:
        """Place ``message`` on ``queue``, scheduling it on the queue's loop when needed."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.call_soon_threadsafe(queue.put_nowait, message)
            return
        queue.put_nowait(message)
