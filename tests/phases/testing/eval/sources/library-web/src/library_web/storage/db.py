'''SQLite engine, session factory, and migration bootstrap.'''

# @trace -> NFR-1, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7

from __future__ import annotations

from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from library_web.database.config import get_database_url

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None

_MIGRATIONS_DIRECTORY = Path(__file__).resolve().parent / 'migrations'


def _ensure_sqlite_directory(url: str) -> None:
    if not url.startswith('sqlite'):
        return
    marker = ':///'
    if marker not in url:
        return
    path_text = url.split(marker, 1)[1]
    if not path_text or path_text == ':memory:':
        return
    path_text = path_text.split('?', 1)[0]
    if not path_text:
        return
    Path(path_text).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def _configure_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, 'connect')
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute('PRAGMA foreign_keys=ON')
            cursor.execute('PRAGMA busy_timeout=5000')
        finally:
            cursor.close()

    @event.listens_for(engine, 'begin')
    def _begin_immediate(connection: Any) -> None:
        connection.exec_driver_sql('BEGIN IMMEDIATE')


def create_engine_from_config() -> Engine:
    url = get_database_url()
    _ensure_sqlite_directory(url)
    engine = create_engine(
        url,
        future=True,
        connect_args={'check_same_thread': False},
    )
    _configure_sqlite(engine)
    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine_from_config()
    return _engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=engine if engine is not None else get_engine(),
            expire_on_commit=False,
            class_=Session,
        )
    return _session_factory


def initialize_database(engine: Engine | None = None) -> None:
    target_engine = engine if engine is not None else get_engine()
    config = Config()
    config.set_main_option('script_location', str(_MIGRATIONS_DIRECTORY))
    config.set_main_option('sqlalchemy.url', str(target_engine.url))
    with target_engine.begin() as connection:
        config.attributes['connection'] = connection
        command.upgrade(config, 'head')
