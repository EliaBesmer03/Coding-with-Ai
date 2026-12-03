"""ChatService component: sign-up identity, user persistence, application controller and wiring."""

# @trace -> class:ChatController, UC-1, REQ-1
from group_chat.chat_service.controller import DEFAULT_SUPPORTED_LANGUAGES, ChatController
from group_chat.chat_service.user import User
from group_chat.chat_service.user_repository import UserRepository

__all__ = [
    "ChatController",
    "DEFAULT_SUPPORTED_LANGUAGES",
    "User",
    "UserRepository",
]
