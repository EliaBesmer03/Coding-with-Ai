"""Persistent domain entities: User, Book and Loan.

Password values are stored only as salted Argon2id hashes; plaintext
passwords never reach a persistent attribute.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

__all__ = ["Book", "Loan", "Role", "User"]

Role = Literal["librarian", "member"]

_PASSWORD_HASHER = PasswordHasher()


# @trace -> class:User, UC-1, UC-3, UC-4, UC-6, UC-7, REQ-1, REQ-3, REQ-4, REQ-6, REQ-7, NFR-1
class User:
    """Persistent account for a librarian or a member.

    ``id`` holds ``0`` until persistence assigns the identifier.
    ``password_hash`` is empty until :meth:`set_initial_password` is called.
    """

    id: int
    name: str
    email: str
    __password_hash: str
    role: Literal["librarian", "member"]

    def __init__(
        self,
        name: str,
        email: str,
        role: Literal["librarian", "member"],
        password_hash: str = "",
        id: int = 0,
    ) -> None:
        self.id = id
        self.name = name
        self.email = email
        self.__password_hash = password_hash
        self.role = role

    @property
    def _password_hash(self) -> str:
        """Stored salted hash, exposed read-only for persistence mappings."""
        return self.__password_hash

    # @trace -> class:User, UC-1, REQ-1, NFR-1, CON-1
    def verify_password(self, password: str) -> bool:
        """Return ``True`` when ``password`` matches the stored salted hash."""
        try:
            return _PASSWORD_HASHER.verify(self.__password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    # @trace -> class:User, UC-3, REQ-3, NFR-1, CON-1
    def set_initial_password(self, password: str) -> None:
        """Store ``password`` as a new salted hash; plaintext is not kept."""
        self.__password_hash = _PASSWORD_HASHER.hash(password)

    def __repr__(self) -> str:
        return f"User(id={self.id!r}, email={self.email!r}, role={self.role!r})"


# @trace -> class:Book, UC-2, UC-4, UC-5, UC-6, UC-7, REQ-2, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1
class Book:
    """Individually lendable catalogue entry with a unique ISBN.

    Availability is derived from the absence of an open loan; no availability
    flag is stored. ``id`` holds ``0`` until persistence assigns the identifier.
    """

    id: int
    title: str
    author: str
    isbn: str

    def __init__(self, title: str, author: str, isbn: str, id: int = 0) -> None:
        self.id = id
        self.title = title
        self.author = author
        self.isbn = isbn

    def __repr__(self) -> str:
        return f"Book(id={self.id!r}, isbn={self.isbn!r}, title={self.title!r})"


# @trace -> class:Loan, UC-4, UC-5, UC-6, UC-7, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1
class Loan:
    """Persistent borrowing record linking one member and one book.

    ``returned_on`` is ``None`` while the loan is open. ``id`` holds ``0``
    until persistence assigns the identifier.
    """

    id: int
    member: User
    book: Book
    borrowed_on: date
    due_date: date
    returned_on: date | None

    def __init__(
        self,
        member: User,
        book: Book,
        borrowed_on: date,
        due_date: date,
        returned_on: date | None = None,
        id: int = 0,
    ) -> None:
        self.id = id
        self.member = member
        self.book = book
        self.borrowed_on = borrowed_on
        self.due_date = due_date
        self.returned_on = returned_on

    # @trace -> class:Loan, UC-5, REQ-5, NFR-1, CON-1
    def close(self, returned_on: date) -> None:
        """Close the loan by recording the return date."""
        self.returned_on = returned_on

    def __repr__(self) -> str:
        return (
            "Loan(id={id!r}, book={book!r}, member={member!r}, "
            "due_date={due_date!r}, returned_on={returned_on!r})"
        ).format(
            id=self.id,
            book=self.book.isbn if isinstance(self.book, Book) else self.book,
            member=self.member.email if isinstance(self.member, User) else self.member,
            due_date=self.due_date,
            returned_on=self.returned_on,
        )
