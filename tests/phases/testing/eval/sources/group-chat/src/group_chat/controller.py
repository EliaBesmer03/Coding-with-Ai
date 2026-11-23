'''Application operations coordinating sessions, storage, translation, and live delivery.'''
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .models import DisplayedMessage, Group, Message, User
from .repositories import GroupRepository, MessageRepository, UserRepository
from .session import Session
from .stream import MessageStream
from .translation import TranslationService

HISTORY_LIMIT = 100
HISTORY_TRANSLATION_CONCURRENCY = 8


# @trace -> class:ChatController, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1, CON-2
class ChatController:
    '''Browser-facing operations with session and membership checks.'''

    __user_repository: UserRepository
    __group_repository: GroupRepository
    __message_repository: MessageRepository
    __translation_service: TranslationService
    __message_stream: MessageStream

    def __init__(
        self,
        user_repository: UserRepository,
        group_repository: GroupRepository,
        message_repository: MessageRepository,
        translation_service: TranslationService,
        message_stream: MessageStream,
    ) -> None:
        self.__user_repository = user_repository
        self.__group_repository = group_repository
        self.__message_repository = message_repository
        self.__translation_service = translation_service
        self.__message_stream = message_stream

    # @trace -> class:ChatController, UC-1, REQ-1, CON-2
    async def sign_up(self, session: Session, name: str, language: str) -> User:
        '''Create the user, then log the session in only on success.'''
        user = self.__user_repository.create(name, language)
        session.log_in(user)
        return user

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-2
    async def create_group(self, session: Session) -> Group:
        '''Create a group whose first member is the session user.'''
        user = session.require_user()
        return self.__group_repository.create(user.user_id)

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-2
    async def list_groups(self, session: Session) -> list[Group]:
        '''List the groups of the session user.'''
        user = session.require_user()
        return self.__group_repository.list_for_user(user.user_id)

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-2
    async def join_group(
        self,
        session: Session,
        group_id: str,
    ) -> list[DisplayedMessage]:
        '''Commit membership, then read the history through open_group.'''
        user = session.require_user()
        group = self.__group_repository.get(group_id)
        group.add_member(user.user_id)
        self.__group_repository.save(group)
        return await self.open_group(session, group_id)

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1, CON-2
    async def open_group(
        self,
        session: Session,
        group_id: str,
    ) -> list[DisplayedMessage]:
        '''Return the last 100 messages rendered for the session user.'''
        user = session.require_user()
        group = self.__group_repository.get(group_id)
        group.require_member(user.user_id)
        messages = self.__message_repository.get_recent(group_id, HISTORY_LIMIT)
        semaphore = asyncio.Semaphore(HISTORY_TRANSLATION_CONCURRENCY)

        async def render_one(message: Message) -> DisplayedMessage:
            async with semaphore:
                return await self.__translation_service.render(message, user.language)

        displayed = await asyncio.gather(
            *(render_one(message) for message in messages)
        )
        return list(displayed)

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1, CON-2
    async def send_message(
        self,
        session: Session,
        group_id: str,
        text: str,
    ) -> Message:
        '''Persist the message in the sender's language, then publish it.'''
        user = session.require_user()
        group = self.__group_repository.get(group_id)
        group.require_member(user.user_id)
        message = self.__message_repository.append(
            group_id,
            user.user_id,
            text,
            user.language,
        )
        await self.__message_stream.publish(message)
        return message

    # @trace -> class:ChatController, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1, CON-2
    async def subscribe_messages(
        self,
        session: Session,
        group_id: str,
    ) -> AsyncIterator[DisplayedMessage]:
        '''Register the live subscription for an authorized member.'''
        user = session.require_user()
        group = self.__group_repository.get(group_id)
        group.require_member(user.user_id)
        return await self.__message_stream.subscribe(group_id, user)
