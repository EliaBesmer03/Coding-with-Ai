'''Browser endpoint handlers for the library web application.'''

from __future__ import annotations

import secrets

from flask import render_template

from library_web.service.library_service import LibraryService


# @trace -> class:LibraryController, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, CON-1
class LibraryController:
    '''Render HTML and delegate authorized use cases to the application service.'''

    def __init__(self, service: LibraryService) -> None:
        self.__service = service

    # @trace -> class:LibraryController, UC-1, REQ-1
    def log_in(self, session: dict[str, int], email: str, password: str) -> str:
        user = self.__service.log_in(email, password)
        if user is None:
            session.clear()
            return render_template('login.html', error='Invalid email or password.', role_code=0)
        session.clear()
        session.sid = secrets.token_urlsafe(32)
        session['user_id'] = user.id
        if user.role == 'librarian':
            session['role_code'] = 1
            return render_template('librarian_home.html', role_code=1)
        session['role_code'] = 2
        return render_template('member_home.html', role_code=2)

    # @trace -> class:LibraryController, UC-2, REQ-2
    def register_book(self, session: dict[str, int], title: str, author: str, isbn: str) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            self.__service.register_book(actor_id, title, author, isbn)
            books = self.__service.list_books(actor_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('catalogue.html', books=books, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-3, REQ-3
    def register_member(self, session: dict[str, int], name: str, email: str) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            member, initial_password = self.__service.register_member(actor_id, name, email)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('member_registered.html', member=member, initial_password=initial_password, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-2, REQ-2
    def list_books(self, session: dict[str, int]) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            books = self.__service.list_books(actor_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('catalogue.html', books=books, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-4, REQ-4
    def lend_book(self, session: dict[str, int], book_id: int, member_id: int) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            loan = self.__service.lend_book(actor_id, book_id, member_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('lend_book.html', loan=loan, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-5, REQ-5
    def return_book(self, session: dict[str, int], book_id: int) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            loan = self.__service.return_book(actor_id, book_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('return_book.html', loan=loan, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-6, REQ-6
    def see_own_loans(self, session: dict[str, int]) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            loans = self.__service.see_own_loans(actor_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('own_loans.html', loans=loans, role_code=session.get('role_code', 0))

    # @trace -> class:LibraryController, UC-7, REQ-7
    def list_overdue_loans(self, session: dict[str, int]) -> str:
        actor_id = session.get('user_id')
        if actor_id is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        try:
            loans = self.__service.list_overdue_loans(actor_id)
        except ValueError as exc:
            return render_template('error.html', message=str(exc), role_code=session.get('role_code', 0))
        return render_template('overdue_loans.html', loans=loans, role_code=session.get('role_code', 0))
