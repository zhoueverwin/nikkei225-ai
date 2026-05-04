"""Postgres connection layer for auth + billing tables.

Transitional: this module coexists with pipeline.db (SQLite) during the
SQLite → Postgres migration. Auth / billing code imports from here. Once the
port script has run and server.py is cut over, pipeline/db.py will be rewritten
to use Postgres and this module collapses into it.
"""

from __future__ import annotations

from contextlib import contextmanager

import psycopg
from psycopg.rows import tuple_row

from config import DATABASE_URL


def _psycopg_url() -> str:
    # psycopg3 does not accept SQLAlchemy's `postgresql+psycopg://` prefix.
    # Strip the driver hint so the raw DSN is usable directly.
    return DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)


def _conn():
    return psycopg.connect(_psycopg_url(), row_factory=tuple_row, autocommit=False)


@contextmanager
def get_connection():
    """Yield a psycopg connection. Caller is responsible for commit/rollback."""
    conn = _conn()
    try:
        yield conn
    finally:
        conn.close()


def ping() -> bool:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return True
    except Exception:
        return False
