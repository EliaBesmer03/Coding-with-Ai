'''SQLite-backed repositories for users, groups, and retained messages.'''
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from uuid import uuid4

from .models import Group, Message, User


class DuplicateNameError(Exception):
    '''Raised when a user name is already taken.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnknownUserError(Exception):
    '''Raised when a referenced user does not exist.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class GroupNotFoundError(Exception):
    '''Raised when a referenced group does not exist.'''

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _connect(database_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


# @trace -> class:UserRepository, UC-1, REQ-1
class UserRepository:
    '''Persists users and their language preferences with atomic name uniqueness.'''

    __connection: sqlite3.Connection
    __lock: threading.Lock

    def __init__(self, database_path: str) -> None:
        self.__lock = threading.Lock()
        self.__connection = _connect(database_path)

    # @trace -> class:UserRepository, UC-1, REQ-1
    def create(self, name: str, language: str) -> User:
        '''Durably save a new user or reject an already-taken name.'''
        user = User(user_id=uuid4().hex, name=name, language=language)
        with self.__lock:
            try:
                with self.__connection:
                    self.__connection.execute(
                        'INSERT INTO users (user_id, name, language) VALUES (?, ?, ?)',
                        (user.user_id, user.name, user.language),
                    )
            except sqlite3.IntegrityError as error:
                raise DuplicateNameError(
                    'the name ' + repr(name) + ' is already taken'
                ) from error
        return user

    # @trace -> class:UserRepository, UC-1, REQ-1
    def get(self, user_id: str) -> User:
        '''Resolve a durably saved user by identifier.'''
        with self.__lock:
            row = self.__connection.execute(
                'SELECT user_id, name, language FROM users WHERE user_id = ?',
                (user_id,),
            ).fetchone()
        if row is None:
            raise UnknownUserError('unknown user ' + user_id)
        return User(
            user_id=str(row['user_id']),
            name=str(row['name']),
            language=str(row['language']),
        )


# @trace -> class:GroupRepository, UC-2, UC-3, UC-4, REQ-2, REQ-3, REQ-4, REQ-6
class GroupRepository:
    '''Persists groups and membership, including the creator as first member.'''

    __connection: sqlite3.Connection
    __lock: threading.Lock

    def __init__(self, database_path: str) -> None:
        self.__lock = threading.Lock()
        self.__connection = _connect(database_path)

    # @trace -> class:GroupRepository, UC-2, REQ-2
    def create(self, creator_id: str) -> Group:
        '''Allocate a group and atomically persist the creator membership.'''
        group = Group(group_id=uuid4().hex)
        group.add_member(creator_id)
        with self.__lock:
            with self.__connection:
                self.__connection.execute(
                    'INSERT INTO groups (group_id) VALUES (?)',
                    (group.group_id,),
                )
                self.__connection.execute(
                    'INSERT OR IGNORE INTO memberships (group_id, user_id) VALUES (?, ?)',
                    (group.group_id, creator_id),
                )
        return group

    # @trace -> class:GroupRepository, UC-2, UC-3, UC-4, UC-5, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7
    def get(self, group_id: str) -> Group:
        '''Load a group together with its persisted members.'''
        with self.__lock:
            row = self.__connection.execute(
                'SELECT group_id FROM groups WHERE group_id = ?',
                (group_id,),
            ).fetchone()
            if row is None:
                raise GroupNotFoundError('unknown group ' + group_id)
            member_rows = self.__connection.execute(
                'SELECT u.user_id, u.name, u.language '
                'FROM memberships m JOIN users u ON u.user_id = m.user_id '
                'WHERE m.group_id = ? ORDER BY u.name',
                (group_id,),
            ).fetchall()
        group = Group(group_id=group_id)
        for member_row in member_rows:
            member = User(
                user_id=str(member_row['user_id']),
                name=str(member_row['name']),
                language=str(member_row['language']),
            )
            group.members.append(member)
            group.add_member(member.user_id)
        return group

    # @trace -> class:GroupRepository, UC-3, REQ-3
    def save(self, group: Group) -> None:
        '''Persist membership additions idempotently, preserving concurrent joins.'''
        member_ids = sorted(set(group._Group__member_ids))
        with self.__lock:
            with self.__connection:
                self.__connection.execute(
                    'INSERT OR IGNORE INTO groups (group_id) VALUES (?)',
                    (group.group_id,),
                )
                for user_id in member_ids:
                    self.__connection.execute(
                        'INSERT OR IGNORE INTO memberships (group_id, user_id) VALUES (?, ?)',
                        (group.group_id, user_id),
                    )

    # @trace -> class:GroupRepository, UC-2, REQ-2
    def list_for_user(self, user_id: str) -> list[Group]:
        '''Return every group the user belongs to.'''
        with self.__lock:
            rows = self.__connection.execute(
                'SELECT g.group_id FROM groups g '
                'JOIN memberships m ON m.group_id = g.group_id '
                'WHERE m.user_id = ? ORDER BY g.rowid',
                (user_id,),
            ).fetchall()
        return [self.get(str(row['group_id'])) for row in rows]


# @trace -> class:MessageRepository, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7
class MessageRepository:
    '''Durably retains original messages and retrieves the latest window.'''

    __connection: sqlite3.Connection
    __lock: threading.Lock

    def __init__(self, database_path: str) -> None:
        self.__lock = threading.Lock()
        self.__connection = _connect(database_path)

    # @trace -> class:MessageRepository, UC-4, REQ-4, REQ-5, REQ-6
    def append(
        self,
        group_id: str,
        sender_id: str,
        text: str,
        source_language: str,
    ) -> Message:
        '''Persist the original text with identity and timestamp before publication.'''
        sent_at = datetime.now(timezone.utc)
        message_id = uuid4().hex
        with self.__lock:
            sender_row = self.__connection.execute(
                'SELECT user_id, name, language FROM users WHERE user_id = ?',
                (sender_id,),
            ).fetchone()
            if sender_row is None:
                raise UnknownUserError('unknown user ' + sender_id)
            sender = User(
                user_id=str(sender_row['user_id']),
                name=str(sender_row['name']),
                language=str(sender_row['language']),
            )
            with self.__connection:
                self.__connection.execute(
                    'INSERT INTO messages '
                    '(message_id, group_id, sender_id, text, source_language, sent_at) '
                    'VALUES (?, ?, ?, ?, ?, ?)',
                    (
                        message_id,
                        group_id,
                        sender_id,
                        text,
                        source_language,
                        sent_at.isoformat(),
                    ),
                )
        return Message(
            message_id=message_id,
            group_id=group_id,
            sender_id=sender_id,
            text=text,
            source_language=source_language,
            sent_at=sent_at,
            sender=sender,
        )

    # @trace -> class:MessageRepository, UC-3, UC-5, REQ-3, REQ-5, REQ-6, REQ-7
    def get_recent(self, group_id: str, limit: int) -> list[Message]:
        '''Return the latest messages of a group in chronological display order.'''
        with self.__lock:
            rows = self.__connection.execute(
                'SELECT m.message_id, m.group_id, m.sender_id, m.text, m.source_language, '
                'm.sent_at, u.name AS sender_name, u.language AS sender_language '
                'FROM messages m JOIN users u ON u.user_id = m.sender_id '
                'WHERE m.group_id = ? ORDER BY m.seq DESC LIMIT ?',
                (group_id, limit),
            ).fetchall()
        messages: list[Message] = []
        for row in reversed(rows):
            sender = User(
                user_id=str(row['sender_id']),
                name=str(row['sender_name']),
                language=str(row['sender_language']),
            )
            messages.append(
                Message(
                    message_id=str(row['message_id']),
                    group_id=str(row['group_id']),
                    sender_id=str(row['sender_id']),
                    text=str(row['text']),
                    source_language=str(row['source_language']),
                    sent_at=datetime.fromisoformat(str(row['sent_at'])),
                    sender=sender,
                )
            )
        return messages
