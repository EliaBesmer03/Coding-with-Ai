"""Domain entities Group and Message.

# @trace -> component:Domain, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9
"""

from __future__ import annotations

from dataclasses import dataclass


# @trace -> class:Group, UC-3, REQ-3, UC-4, REQ-4
@dataclass(init=False)
class Group:
    """A named conversation that holds a chronological message history.

    ``id`` stays ``0`` until the storage layer assigns the server-side
    identifier when the group is persisted.
    """

    id: int
    name: str

    # @trace -> class:Group, UC-3, REQ-3
    def __init__(self, name: str) -> None:
        self.id = 0
        self.name = name


# @trace -> class:Message, UC-4, REQ-4, UC-5, REQ-5, UC-6, REQ-7, REQ-8, REQ-9, NFR-2, UC-7, REQ-6
@dataclass(init=False)
class Message:
    """A text message in a group with the sender's name and sign-up language.

    ``id`` stays ``0`` and ``created_at`` stays ``0.0`` until the storage layer
    assigns the server-side identifier and server timestamp when the message is
    persisted. ``group`` is the association to the Group the message belongs to
    (many messages to one group) and is kept in sync with ``group_id``.
    """

    id: int
    group_id: int
    sender_id: int
    sender_name: str
    source_language: str
    text: str
    created_at: float
    group: Group

    # @trace -> class:Message, UC-5, REQ-5, UC-7, REQ-6
    def __init__(
        self,
        group_id: int,
        sender_id: int,
        sender_name: str,
        source_language: str,
        text: str,
    ) -> None:
        self.id = 0
        self.group_id = group_id
        self.sender_id = sender_id
        self.sender_name = sender_name
        self.source_language = source_language
        self.text = text
        self.created_at = 0.0
        # Association target (multiplicity 1): the referenced Group is resolved
        # by the storage layer after persistence; only its identifier is known
        # here, so the placeholder carries the same id and an unset name.
        self.group = Group(name="")
        self.group.id = group_id
