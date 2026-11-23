'''Browser session adapter for the group chat application.'''
from __future__ import annotations

from collections.abc import Callable, MutableMapping
from typing import Any
from uuid import uuid4

from .models import User


class AuthenticationError(Exception):
    '''Raised when a request carries no logged-in user.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# @trace -> class:Session, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-6, CON-2
class Session:
    '''Framework-managed browser session identifying the logged-in user.'''

    __session_id: str
    __user: User | None
    __store: MutableMapping[str, Any]
    __user_loader: Callable[[str], User]

    def __init__(
        self,
        store: MutableMapping[str, Any],
        user_loader: Callable[[str], User],
    ) -> None:
        self.__store = store
        self.__user_loader = user_loader
        session_id = store.get('session_id')
        if not isinstance(session_id, str) or session_id == '':
            session_id = uuid4().hex
            store['session_id'] = session_id
        self.__session_id = session_id
        self.__user = None

    # @trace -> class:Session, UC-1, REQ-1, CON-2
    def log_in(self, user: User) -> None:
        '''Record the authenticated user so later requests resolve it.'''
        self.__user = user
        self.__store['user_id'] = user.user_id

    # @trace -> class:Session, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-2
    def require_user(self) -> User:
        '''Return the logged-in user or reject the request.'''
        if self.__user is not None:
            return self.__user
        user_id = self.__store.get('user_id')
        if not isinstance(user_id, str) or user_id == '':
            raise AuthenticationError('no user is logged in for this session')
        user = self.__user_loader(user_id)
        self.__user = user
        return user
