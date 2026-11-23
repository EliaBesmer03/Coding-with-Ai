"""Application service coordinating library use cases."""

import secrets
import string
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from library_web.domain.models import Book, Loan, User
from library_web.storage.repository import LibraryRepository

_LIBRARY_TIMEZONE = ZoneInfo("UTC")
_INITIAL_PASSWORD_ALPHABET = string.ascii_letters + string.digits
_INITIAL_PASSWORD_LENGTH = 16
_LOAN_TERM_DAYS = 21


# @trace -> class:LibraryService, UC-1, REQ-1
# @trace -> class:LibraryService, UC-2, REQ-2
# @trace -> class:LibraryService, UC-3, REQ-3
# @trace -> class:LibraryService, UC-4, REQ-4
# @trace -> class:LibraryService, UC-5, REQ-5
# @trace -> class:LibraryService, UC-6, REQ-6
# @trace -> class:LibraryService, UC-7, REQ-7
class LibraryService:
    """Coordinates authentication, authorization, registration, and circulation."""

    __repository: LibraryRepository

    def __init__(self, repository: LibraryRepository) -> None:
        self.__repository = repository

    # @trace -> class:LibraryService, UC-1, REQ-1
    def log_in(self, email: str, password: str) -> User | None:
        """Authenticate a user by email and password."""
        user = self.__repository.find_user_by_email(email)
        if user is None:
            return None
        if not user.verify_password(password):
            return None
        return user

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def register_book(
        self,
        actor_id: int,
        title: str,
        author: str,
        isbn: str,
    ) -> Book:
        """Register a new book after authorizing the librarian."""
        self.__require_role(actor_id, "librarian")
        book = Book(title=title, author=author, isbn=isbn)
        return self.__repository.add_book(book)

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def register_member(
        self,
        actor_id: int,
        name: str,
        email: str,
    ) -> tuple[User, str]:
        """Register a member and return the saved account with its initial password."""
        self.__require_role(actor_id, "librarian")
        initial_password = "".join(
            secrets.choice(_INITIAL_PASSWORD_ALPHABET)
            for _ in range(_INITIAL_PASSWORD_LENGTH)
        )
        member = User(name=name, email=email, role="member")
        member.set_initial_password(initial_password)
        saved_member = self.__repository.add_user(member)
        return saved_member, initial_password

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def list_books(self, actor_id: int) -> list[Book]:
        """List catalogue books for an authorized librarian."""
        self.__require_role(actor_id, "librarian")
        return self.__repository.list_books()

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def lend_book(self, actor_id: int, book_id: int, member_id: int) -> Loan:
        """Lend an available book to a member for twenty-one calendar days."""
        self.__require_role(actor_id, "librarian")

        member = self.__repository.get_user(member_id)
        if member is None:
            raise ValueError("member not found")
        if member.role != "member":
            raise ValueError("borrower is not a member")

        book = self.__repository.get_book(book_id)
        if book is None:
            raise ValueError("book not found")

        today = datetime.now(_LIBRARY_TIMEZONE).date()
        loan = Loan(
            member=member,
            book=book,
            borrowed_on=today,
            due_date=today + timedelta(days=_LOAN_TERM_DAYS),
            returned_on=None,
        )
        return self.__repository.add_loan(loan)

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def return_book(self, actor_id: int, book_id: int) -> Loan:
        """Record a book return and close its open loan."""
        self.__require_role(actor_id, "librarian")
        today = datetime.now(_LIBRARY_TIMEZONE).date()
        return self.__repository.close_loan(book_id, today)

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def see_own_loans(self, actor_id: int) -> list[Loan]:
        """Return all open loans belonging to the authenticated member."""
        self.__require_role(actor_id, "member")
        return self.__repository.list_open_loans(actor_id)

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def list_overdue_loans(self, actor_id: int) -> list[Loan]:
        """Return all open loans due before today for an authorized librarian."""
        self.__require_role(actor_id, "librarian")
        today = datetime.now(_LIBRARY_TIMEZONE).date()
        return self.__repository.list_overdue_loans(today)

    # @trace -> class:LibraryService, UC-2, REQ-2
    # @trace -> class:LibraryService, UC-3, REQ-3
    # @trace -> class:LibraryService, UC-4, REQ-4
    # @trace -> class:LibraryService, UC-5, REQ-5
    # @trace -> class:LibraryService, UC-6, REQ-6
    # @trace -> class:LibraryService, UC-7, REQ-7
    def __require_role(
        self,
        actor_id: int,
        role: Literal["librarian", "member"],
    ) -> User:
        """Load the persisted actor and verify the required role."""
        actor = self.__repository.get_user(actor_id)
        if actor is None:
            raise PermissionError("authenticated account not found")
        if actor.role != role:
            raise PermissionError("actor does not have the required role")
        return actor
