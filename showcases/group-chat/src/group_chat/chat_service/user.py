"""The User entity: a signed-up person with a display name, a preferred sign-up language and left groups."""

from __future__ import annotations

from typing import TYPE_CHECKING

from group_chat.domain.entities import Group, Message

if TYPE_CHECKING:
    from group_chat.chat_service.controller import ChatController


# @trace -> class:User, UC-1, REQ-1, UC-2, REQ-2, UC-7, REQ-6, UC-8, REQ-12
class User:
    """A signed-up person identified by a server-assigned id.

    The display name is not required to be unique and the language chosen at
    sign-up is kept as the target language for every message this user reads.
    The left group ids record the groups this user has left.
    """

    id: int
    name: str
    language: str
    left_group_ids: set[int]
    messages: list[Message]
    controller: ChatController

    # @trace -> class:User, UC-1, REQ-1
    def __init__(self, name: str, language: str) -> None:
        self.id = 0
        self.name = name
        self.language = language
        self.left_group_ids = set()
        self.messages = []

    # @trace -> class:User, UC-1, REQ-1
    def attach_controller(self, controller: ChatController) -> None:
        """Bind this user to the application controller used for the chat actions."""
        self.controller = controller

    # @trace -> class:User, UC-1, REQ-1
    # @trace -> REQ-10
    def sign_up(self, name: str, language: str) -> User | None:
        """Sign up with a display name and a preferred language."""
        return self.controller.sign_up(name, language)

    # @trace -> class:User, UC-2, REQ-2
    # @trace -> REQ-10
    def resume_session(self, user_id: int) -> User | None:
        """Resume a stored session by the server-assigned user id."""
        return self.controller.resume_session(user_id)

    # @trace -> class:User, UC-3, REQ-3
    def create_group(self, name: str) -> Group | None:
        """Create a group owned by this user."""
        return self.controller.create_group(self.id, name)

    # @trace -> class:User, UC-4, REQ-4
    # @trace -> REQ-9, REQ-11, REQ-12
    def list_groups(self) -> list[Group]:
        """List the groups shown in this user's group overview."""
        return self.controller.list_groups(self.id)

    # @trace -> class:User, UC-4, REQ-4
    # @trace -> REQ-9, REQ-12
    # @trace -> REQ-11
    def open_group(self, group_id: int) -> list[Message] | None:
        """Open a group not left by this user and load its stored message history."""
        return self.controller.open_group(self.id, group_id)

    # @trace -> class:User, UC-5, REQ-5
    def send_message(self, group_id: int, text: str) -> Message | None:
        """Send a text message to a group."""
        return self.controller.send_message(self.id, group_id, text)

    # @trace -> class:User, UC-6, REQ-7
    def subscribe(self, group_id: int) -> None:
        """Subscribe to live messages of the group whose conversation view is open."""
        self.controller.subscribe(group_id, self.id)

    # @trace -> class:User, UC-6, REQ-7
    def unsubscribe(self, group_id: int) -> None:
        """Unsubscribe from live messages when the conversation view is left."""
        self.controller.unsubscribe(group_id, self.id)

    # @trace -> class:User, UC-8, REQ-12
    def leave_group(self, group_id: int) -> bool:
        """Leave a group currently listed for this user."""
        return self.controller.leave_group(self.id, group_id)
