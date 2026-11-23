'''Concrete relational repository for accounts, books, and circulation.'''

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any, TypeVar

from sqlalchemy import Select, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from library_web.domain.models import Book, Loan, User
from library_web.storage.db import get_session_factory
from library_web.storage.schema import books, loans, users

_T = TypeVar('_T')

OPEN_LOAN_LIMIT = 5

_PASSWORD_HASH_ATTRS = ('_password_hash', 'password_hash', 'hashed_password', 'password')

_LOAN_SELECT: Select[Any] = (
    select(
        loans.c.id,
        loans.c.member_id,
        loans.c.book_id,
        loans.c.borrowed_on,
        loans.c.due_date,
        loans.c.returned_on,
        users.c.id.label('user_id'),
        users.c.name.label('user_name'),
        users.c.email.label('user_email'),
        users.c.role.label('user_role'),
        users.c.password_hash.label('user_password_hash'),
        books.c.id.label('book_record_id'),
        books.c.title.label('book_title'),
        books.c.author.label('book_author'),
        books.c.isbn.label('book_isbn'),
    )
    .select_from(
        loans.join(users, users.c.id == loans.c.member_id).join(
            books, books.c.id == loans.c.book_id
        )
    )
)


# @trace -> class:LibraryRepository, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1
class LibraryRepository:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = (
            session_factory if session_factory is not None else get_session_factory()
        )

    # @trace -> UC-1, REQ-1, UC-2, REQ-2, UC-3, REQ-3, UC-4, REQ-4, UC-5, REQ-5, UC-6, REQ-6, UC-7, REQ-7
    def get_user(self, user_id: int) -> User | None:
        with self._session_factory() as session:
            row = (
                session.execute(select(users).where(users.c.id == user_id))
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return _user_from_row(row)

    # @trace -> UC-1, REQ-1
    def find_user_by_email(self, email: str) -> User | None:
        with self._session_factory() as session:
            row = (
                session.execute(select(users).where(users.c.email == email))
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return _user_from_row(row)

    # @trace -> UC-3, REQ-3, REQ-1
    def add_user(self, user: User) -> User:
        values = {
            'name': getattr(user, 'name', ''),
            'email': user.email,
            'role': user.role,
            'password_hash': _password_hash(user),
        }
        try:
            with self._session_factory() as session:
                with session.begin():
                    result = session.execute(insert(users).values(**values))
                    user_id = int(result.inserted_primary_key[0])
                    row = (
                        session.execute(select(users).where(users.c.id == user_id))
                        .mappings()
                        .one()
                    )
                saved = _user_from_row(row)
        except IntegrityError as exc:
            if _is_unique_violation(exc, 'users', 'email'):
                raise ValueError('email already registered') from exc
            raise
        _assign_id(user, saved.id)
        return saved

    # @trace -> UC-4, REQ-4, UC-2, REQ-2
    def get_book(self, book_id: int) -> Book | None:
        with self._session_factory() as session:
            row = (
                session.execute(select(books).where(books.c.id == book_id))
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return _book_from_row(row)

    # @trace -> UC-2, REQ-2
    def add_book(self, book: Book) -> Book:
        values = {
            'title': book.title,
            'author': book.author,
            'isbn': book.isbn,
        }
        try:
            with self._session_factory() as session:
                with session.begin():
                    result = session.execute(insert(books).values(**values))
                    book_id = int(result.inserted_primary_key[0])
                    row = (
                        session.execute(select(books).where(books.c.id == book_id))
                        .mappings()
                        .one()
                    )
                saved = _book_from_row(row)
        except IntegrityError as exc:
            if _is_unique_violation(exc, 'books', 'isbn'):
                raise ValueError('duplicate ISBN') from exc
            raise
        _assign_id(book, saved.id)
        return saved

    # @trace -> UC-2, REQ-2, UC-4, REQ-4
    def list_books(self) -> list[Book]:
        with self._session_factory() as session:
            rows = (
                session.execute(select(books).order_by(books.c.title, books.c.id))
                .mappings()
                .all()
            )
        return [_book_from_row(row) for row in rows]

    # @trace -> UC-4, REQ-4
    def add_loan(self, loan: Loan) -> Loan:
        member_id = _loan_member_id(loan)
        book_id = _loan_book_id(loan)
        values = {
            'member_id': member_id,
            'book_id': book_id,
            'borrowed_on': loan.borrowed_on,
            'due_date': loan.due_date,
            'returned_on': getattr(loan, 'returned_on', None),
        }
        try:
            with self._session_factory() as session:
                with session.begin():
                    member_row = (
                        session.execute(select(users).where(users.c.id == member_id))
                        .mappings()
                        .one_or_none()
                    )
                    if member_row is None or member_row['role'] != 'member':
                        raise ValueError('borrower is not a member')
                    book_row = (
                        session.execute(select(books).where(books.c.id == book_id))
                        .mappings()
                        .one_or_none()
                    )
                    if book_row is None:
                        raise ValueError('book does not exist')
                    open_count = session.execute(
                        select(func.count())
                        .select_from(loans)
                        .where(
                            loans.c.member_id == member_id,
                            loans.c.returned_on.is_(None),
                        )
                    ).scalar_one()
                    if int(open_count) >= OPEN_LOAN_LIMIT:
                        raise ValueError('member loan limit reached')
                    open_for_book = session.execute(
                        select(loans.c.id).where(
                            loans.c.book_id == book_id,
                            loans.c.returned_on.is_(None),
                        )
                    ).first()
                    if open_for_book is not None:
                        raise ValueError('book already lent')
                    result = session.execute(insert(loans).values(**values))
                    loan_id = int(result.inserted_primary_key[0])
                    row = (
                        session.execute(_LOAN_SELECT.where(loans.c.id == loan_id))
                        .mappings()
                        .one()
                    )
                saved = _loan_from_row(row)
        except IntegrityError as exc:
            if _is_unique_violation(exc, 'loans', 'book_id'):
                raise ValueError('book already lent') from exc
            raise
        _assign_id(loan, saved.id)
        return saved

    # @trace -> UC-5, REQ-5
    def close_loan(self, book_id: int, returned_on: date) -> Loan:
        with self._session_factory() as session:
            with session.begin():
                row = (
                    session.execute(
                        _LOAN_SELECT.where(
                            loans.c.book_id == book_id,
                            loans.c.returned_on.is_(None),
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if row is None:
                    raise ValueError('book has no open loan')
                open_loan = _loan_from_row(row)
                open_loan.close(returned_on)
                closed_on = getattr(open_loan, 'returned_on', returned_on)
                session.execute(
                    update(loans)
                    .where(loans.c.id == open_loan.id)
                    .values(returned_on=closed_on)
                )
                updated = (
                    session.execute(_LOAN_SELECT.where(loans.c.id == open_loan.id))
                    .mappings()
                    .one()
                )
            return _loan_from_row(updated)

    # @trace -> UC-6, REQ-6
    def list_open_loans(self, member_id: int) -> list[Loan]:
        with self._session_factory() as session:
            rows = (
                session.execute(
                    _LOAN_SELECT.where(
                        loans.c.member_id == member_id,
                        loans.c.returned_on.is_(None),
                    ).order_by(loans.c.due_date, loans.c.id)
                )
                .mappings()
                .all()
            )
        return [_loan_from_row(row) for row in rows]

    # @trace -> UC-7, REQ-7
    def list_overdue_loans(self, today: date) -> list[Loan]:
        with self._session_factory() as session:
            rows = (
                session.execute(
                    _LOAN_SELECT.where(
                        loans.c.returned_on.is_(None),
                        loans.c.due_date < today,
                    ).order_by(loans.c.due_date, loans.c.id)
                )
                .mappings()
                .all()
            )
        return [_loan_from_row(row) for row in rows]


def _instantiate(cls: type[_T], values: dict[str, Any]) -> _T:
    try:
        return cls(**values)
    except TypeError:
        instance = cls.__new__(cls)
        for key, value in values.items():
            setattr(instance, key, value)
        return instance


def _assign_id(entity: object, entity_id: int) -> None:
    try:
        setattr(entity, 'id', entity_id)
    except AttributeError:
        return


def _password_hash(user: User) -> str:
    for attribute in _PASSWORD_HASH_ATTRS:
        value = getattr(user, attribute, None)
        if isinstance(value, str) and value:
            return value
    raise ValueError('user password hash is not set')


def _user_from_row(row: Mapping[str, Any]) -> User:
    return _instantiate(
        User,
        {
            'id': row['id'],
            'name': row['name'],
            'email': row['email'],
            'role': row['role'],
            'password_hash': row['password_hash'],
        },
    )


def _book_from_row(row: Mapping[str, Any]) -> Book:
    return _instantiate(
        Book,
        {
            'id': row['id'],
            'title': row['title'],
            'author': row['author'],
            'isbn': row['isbn'],
        },
    )


def _loan_from_row(row: Mapping[str, Any]) -> Loan:
    member = _instantiate(
        User,
        {
            'id': row['user_id'],
            'name': row['user_name'],
            'email': row['user_email'],
            'role': row['user_role'],
            'password_hash': row['user_password_hash'],
        },
    )
    book = _instantiate(
        Book,
        {
            'id': row['book_record_id'],
            'title': row['book_title'],
            'author': row['book_author'],
            'isbn': row['book_isbn'],
        },
    )
    return _instantiate(
        Loan,
        {
            'id': row['id'],
            'member': member,
            'book': book,
            'member_id': row['member_id'],
            'book_id': row['book_id'],
            'borrowed_on': row['borrowed_on'],
            'due_date': row['due_date'],
            'returned_on': row['returned_on'],
        },
    )


def _loan_member_id(loan: Loan) -> int:
    member_id = getattr(loan, 'member_id', None)
    if isinstance(member_id, int):
        return member_id
    member = getattr(loan, 'member', None)
    if member is None:
        raise ValueError('loan has no member')
    return int(member.id)


def _loan_book_id(loan: Loan) -> int:
    book_id = getattr(loan, 'book_id', None)
    if isinstance(book_id, int):
        return book_id
    book = getattr(loan, 'book', None)
    if book is None:
        raise ValueError('loan has no book')
    return int(book.id)


def _is_unique_violation(exc: IntegrityError, table: str, column: str) -> bool:
    message = str(exc.orig).lower()
    if 'unique' not in message:
        return False
    return (
        f'{table}.{column}' in message
        or f'uq_{table}' in message
        or f'ix_{table}' in message
    )
