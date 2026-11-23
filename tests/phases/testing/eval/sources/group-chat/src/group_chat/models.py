'''Domain models for the group chat application.'''
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .controller import ChatController
    from .session import Session


class MembershipError(Exception):
    '''Raised when a user is not a member of the requested group.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# @trace -> class:User, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-5
@dataclass(frozen=True)
class User:
    '''A registered person with a unique name and a saved preferred language.'''

    user_id: str
    name: str
    language: str

    # @trace -> class:User, UC-1, REQ-1, CON-2
    async def sign_up(
        self,
        controller: ChatController,
        session: Session,
        name: str,
        language: str,
    ) -> User:
        '''Ask the browser-facing controller to register this user.'''
        return await controller.sign_up(session, name, language)

    # @trace -> class:User, UC-2, REQ-2, CON-2
    async def create_group(self, controller: ChatController, session: Session) -> Group:
        '''Create a group and become its first member.'''
        return await controller.create_group(session)

    # @trace -> class:User, UC-2, REQ-2, CON-2
    async def list_groups(
        self,
        controller: ChatController,
        session: Session,
    ) -> list[Group]:
        '''Load the groups this user belongs to.'''
        return await controller.list_groups(session)

    # @trace -> class:User, UC-3, REQ-3, CON-2
    async def join_group(
        self,
        controller: ChatController,
        session: Session,
        group_id: str,
    ) -> list[DisplayedMessage]:
        '''Join an existing group and read its translated history.'''
        return await controller.join_group(session, group_id)

    # @trace -> class:User, UC-5, REQ-5, REQ-6, REQ-7, CON-1, CON-2
    async def open_group(
        self,
        controller: ChatController,
        session: Session,
        group_id: str,
    ) -> list[DisplayedMessage]:
        '''Open a group and read its last 100 messages in the user's language.'''
        return await controller.open_group(session, group_id)

    # @trace -> class:User, UC-4, REQ-4, NFR-1, CON-2
    async def send_message(
        self,
        controller: ChatController,
        session: Session,
        group_id: str,
        text: str,
    ) -> Message:
        '''Send a message written in this user's own language.'''
        return await controller.send_message(session, group_id, text)

    # @trace -> class:User, UC-5, REQ-5, REQ-6, REQ-7, NFR-1, CON-2
    async def subscribe_messages(
        self,
        controller: ChatController,
        session: Session,
        group_id: str,
    ) -> AsyncIterator[DisplayedMessage]:
        '''Establish the live message stream for this user.'''
        return await controller.subscribe_messages(session, group_id)


# @trace -> class:Group, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-6
class Group:
    '''An identifiable chat group that controls membership and owns its history.'''

    group_id: str
    members: list[User]
    retained_history: list[Message]
    __member_ids: set[str]

    def __init__(self, group_id: str) -> None:
        self.group_id = group_id
        self.members = []
        self.retained_history = []
        self.__member_ids = set()

    # @trace -> class:Group, UC-2, UC-3, REQ-2, REQ-3
    def add_member(self, user_id: str) -> None:
        '''Add a member idempotently, keyed by the stable user identifier.'''
        self.__member_ids.add(user_id)

    # @trace -> class:Group, UC-3, UC-4, UC-5, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7
    def require_member(self, user_id: str) -> None:
        '''Reject a user who does not belong to this group.'''
        if user_id not in self.__member_ids:
            raise MembershipError(
                'user ' + user_id + ' is not a member of group ' + self.group_id
            )


# @trace -> class:Message, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7
@dataclass(frozen=True)
class Message:
    '''An immutable, retained message with stable identity and original text.'''

    message_id: str
    group_id: str
    sender_id: str
    text: str
    source_language: str
    sent_at: datetime
    sender: User


# @trace -> class:DisplayedMessage, UC-5, REQ-5, REQ-6, REQ-7
@dataclass(frozen=True)
class DisplayedMessage:
    '''An immutable reader-specific presentation of one retained message.'''

    message: Message
    text: str
    language: str
    note: str | None
