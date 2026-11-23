'''Flask application wiring for the library web interface.'''

from __future__ import annotations

import os

from flask import Flask, Response, redirect, render_template, request, session, url_for
from flask_session import Session
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect

from library_web.service.library_service import LibraryService
from library_web.storage.db import create_engine_from_config, get_session_factory, initialize_database
from library_web.storage.repository import LibraryRepository
from library_web.web.controller import LibraryController


# @trace -> NFR-1
db = SQLAlchemy()


# @trace -> UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1, CON-1
def create_app() -> Flask:
    app = Flask(__name__)
    database_url = os.environ.get('DATABASE_URL', 'sqlite:////data/library.db')
    marker = 'sqlite:///'
    if database_url.startswith(marker):
        database_path = database_url[len(marker):].split('?', 1)[0]
        if database_path and database_path != ':memory:':
            parent = os.path.dirname(database_path)
            if parent:
                os.makedirs(parent, exist_ok=True)

    app.config.update(
        SECRET_KEY=os.environ.get('SECRET_KEY', 'dev-insecure-secret-key'),
        DATABASE_URL=database_url,
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_TYPE='sqlalchemy',
        SESSION_SQLALCHEMY=db,
        SESSION_SQLALCHEMY_TABLE='web_sessions',
        SESSION_PERMANENT=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '1') == '1',
    )

    if database_url.startswith('sqlite'):
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'connect_args': {'check_same_thread': False}}

    db.init_app(app)
    Session(app)
    CSRFProtect(app)

    engine = create_engine_from_config()
    initialize_database(engine)
    session_factory = get_session_factory(engine)
    repository = LibraryRepository(session_factory)
    controller = LibraryController(LibraryService(repository))

    @app.after_request
    def add_no_store(response: Response) -> Response:
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error: CSRFError) -> str:
        return render_template('error.html', message='Invalid or missing CSRF token.', role_code=session.get('role_code', 0))

    def require_librarian() -> str | None:
        if session.get('user_id') is None:
            return render_template('error.html', message='Authentication required.', role_code=0)
        if session.get('role_code') != 1:
            return render_template('error.html', message='Librarian access required.', role_code=session.get('role_code', 0))
        return None

    def parse_int(value: str | None) -> int | None:
        if value is None or value == '':
            return None
        try:
            return int(value)
        except ValueError:
            return None

    @app.get('/')
    def index() -> Response | str:
        if session.get('user_id') is None:
            return redirect(url_for('login'))
        if session.get('role_code') == 1:
            return render_template('librarian_home.html', role_code=1)
        return render_template('member_home.html', role_code=2)

    @app.route('/login', methods=['GET', 'POST'])
    def login() -> Response | str:
        if request.method == 'POST':
            return controller.log_in(session, request.form.get('email', ''), request.form.get('password', ''))
        if session.get('user_id') is not None:
            return redirect(url_for('index'))
        return render_template('login.html', role_code=0)

    @app.get('/logout')
    def logout() -> Response:
        session.clear()
        return redirect(url_for('login'))

    @app.get('/catalogue')
    def catalogue() -> str:
        return controller.list_books(session)

    @app.route('/books/register', methods=['GET', 'POST'])
    def register_book() -> Response | str:
        forbidden = require_librarian()
        if forbidden is not None:
            return forbidden
        if request.method == 'GET':
            return render_template('register_book.html', role_code=session.get('role_code', 0))
        return controller.register_book(session, request.form.get('title', ''), request.form.get('author', ''), request.form.get('isbn', ''))

    @app.route('/members/register', methods=['GET', 'POST'])
    def register_member() -> Response | str:
        forbidden = require_librarian()
        if forbidden is not None:
            return forbidden
        if request.method == 'GET':
            return render_template('register_member.html', role_code=session.get('role_code', 0))
        return controller.register_member(session, request.form.get('name', ''), request.form.get('email', ''))

    @app.route('/loans/lend', methods=['GET', 'POST'])
    def lend_book() -> Response | str:
        forbidden = require_librarian()
        if forbidden is not None:
            return forbidden
        if request.method == 'GET':
            return render_template('lend_book.html', role_code=session.get('role_code', 0))
        book_id = parse_int(request.form.get('book_id'))
        member_id = parse_int(request.form.get('member_id'))
        if book_id is None or member_id is None:
            return render_template('error.html', message='Book ID and member ID must be integers.', role_code=session.get('role_code', 0))
        return controller.lend_book(session, book_id, member_id)

    @app.route('/loans/return', methods=['GET', 'POST'])
    def return_book() -> Response | str:
        forbidden = require_librarian()
        if forbidden is not None:
            return forbidden
        if request.method == 'GET':
            return render_template('return_book.html', role_code=session.get('role_code', 0))
        book_id = parse_int(request.form.get('book_id'))
        if book_id is None:
            return render_template('error.html', message='Book ID must be an integer.', role_code=session.get('role_code', 0))
        return controller.return_book(session, book_id)

    @app.get('/loans/own')
    def own_loans() -> str:
        return controller.see_own_loans(session)

    @app.get('/loans/overdue')
    def overdue_loans() -> str:
        return controller.list_overdue_loans(session)

    return app


def __getattr__(name: str) -> Flask:
    """Create the WSGI application lazily for Gunicorn's ``app`` attribute."""
    if name == "app":
        return create_app()
    raise AttributeError(name)
