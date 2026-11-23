'''In-memory live delivery of reader-specific message presentations.'''
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .models import DisplayedMessage, Message, User
from .translation import TranslationService

QUEUE_CAPACITY = 256


# @trace -> class:MessageStream, UC-4, UC-5, REQ-4, REQ-5, REQ-7, NFR-1, CON-2
class MessageStream:
    '''Maintains active reader subscriptions indexed by group and language.'''

    __translation_service: TranslationService
    __subscriptions: dict[str, dict[str, list[asyncio.Queue[DisplayedMessage]]]]

    def __init__(self, translation_service: TranslationService) -> None:
        self.__translation_service = translation_service
        self.__subscriptions = {}

    # @trace -> class:MessageStream, UC-4, REQ-4, REQ-5, REQ-7, NFR-1, CON-2
    async def publish(self, message: Message) -> None:
        '''Enqueue original text immediately, then schedule final translations.'''
        languages = self.__subscriptions.get(message.group_id, {})
        for language in list(languages.keys()):
            provisional = DisplayedMessage(
                message=message,
                text=message.text,
                language=message.source_language,
                note=None,
            )
            for queue in list(languages.get(language, [])):
                self.__enqueue(queue, provisional)
            if language != message.source_language:
                asyncio.create_task(self.__deliver_final(message, language))

    # @trace -> class:MessageStream, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1
    async def __deliver_final(self, message: Message, language: str) -> None:
        final = await self.__translation_service.render(message, language)
        languages = self.__subscriptions.get(message.group_id, {})
        for queue in list(languages.get(language, [])):
            self.__enqueue(queue, final)

    # @trace -> class:MessageStream, UC-4, UC-5, NFR-1, CON-2
    def __enqueue(
        self,
        queue: asyncio.Queue[DisplayedMessage],
        item: DisplayedMessage,
    ) -> None:
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            return

    # @trace -> class:MessageStream, UC-5, REQ-5, REQ-6, REQ-7, NFR-1, CON-2
    async def subscribe(
        self,
        group_id: str,
        reader: User,
    ) -> AsyncIterator[DisplayedMessage]:
        '''Register an active reader queue and return its asynchronous iterator.'''
        queue: asyncio.Queue[DisplayedMessage] = asyncio.Queue(maxsize=QUEUE_CAPACITY)
        languages = self.__subscriptions.setdefault(group_id, {})
        languages.setdefault(reader.language, []).append(queue)

        async def iterator() -> AsyncIterator[DisplayedMessage]:
            try:
                while True:
                    item = await queue.get()
                    yield item
            finally:
                self.__remove(group_id, reader.language, queue)

        return iterator()

    # @trace -> class:MessageStream, UC-5, NFR-1, CON-2
    def __remove(
        self,
        group_id: str,
        language: str,
        queue: asyncio.Queue[DisplayedMessage],
    ) -> None:
        languages = self.__subscriptions.get(group_id)
        if languages is None:
            return
        queues = languages.get(language)
        if queues is None:
            return
        if queue in queues:
            queues.remove(queue)
        if not queues:
            del languages[language]
        if not languages:
            del self.__subscriptions[group_id]
