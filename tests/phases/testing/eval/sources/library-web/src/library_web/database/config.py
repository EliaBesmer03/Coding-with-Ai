"""Durable SQLite database location and SQLAlchemy URL construction.

# @trace -> NFR-1, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7

The database file lives on the Docker named volume mounted at ``/data`` so that
committed accounts, books and loans survive application restarts and container
replacement while the volume is retained.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.engine import URL

# @trace -> NFR-1
DEFAULT_DATABASE_DIRECTORY: Path = Path("/data")

# @trace -> NFR-1
DEFAULT_DATABASE_FILENAME: str = "library.db"

# @trace -> NFR-1
DATABASE_PATH_ENVIRONMENT_VARIABLE: str = "LIBRARY_WEB_DATABASE_PATH"


# @trace -> NFR-1, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7
def get_database_path() -> Path:
    """Return the absolute path of the durable SQLite database file.

    The location defaults to the file ``library.db`` inside ``/data`` on the
    Docker named volume. An explicit path may be supplied through the
    ``LIBRARY_WEB_DATABASE_PATH`` environment variable.
    """
    configured = os.environ.get(DATABASE_PATH_ENVIRONMENT_VARIABLE)
    if configured:
        return Path(configured).expanduser().resolve()
    return (DEFAULT_DATABASE_DIRECTORY / DEFAULT_DATABASE_FILENAME).resolve()


# @trace -> NFR-1
def get_database_url() -> str:
    """Return the SQLAlchemy database URL for the durable SQLite database."""
    configured_url = os.environ.get("DATABASE_URL")
    if configured_url:
        return configured_url
    return URL.create("sqlite", database=str(get_database_path())).render_as_string(
        hide_password=False
    )
