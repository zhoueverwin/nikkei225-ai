"""sqlite3.Connection-compatible wrapper over psycopg3.

Lets pipeline/db.py functions work against Postgres with minimal changes.
- Translates SQLite SQL dialect to Postgres on the fly (?-placeholders, datetime('now')).
- Returns rows as dicts that match sqlite3.Row's [key]/dict()/keys() behavior.
- Normalises Postgres-native types (datetime, date, dict) back to strings so existing
  callers that expect SQLite's TEXT-everything see no change.

This module is loaded only when DB_BACKEND=postgres. SQLite remains the default.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Iterable, Optional

import psycopg
from psycopg.rows import dict_row


# ---------------------------------------------------------------------------
# SQL dialect translation
# ---------------------------------------------------------------------------

_DATETIME_NOW_RE = re.compile(r"datetime\(\s*['\"]now['\"]\s*\)", re.IGNORECASE)
_PRAGMA_RE = re.compile(r"^\s*PRAGMA\b.*$", re.IGNORECASE | re.MULTILINE)
# SQLite GLOB → Postgres SIMILAR TO (semantics match for character-class patterns).
_GLOB_RE = re.compile(r"\bGLOB\b", re.IGNORECASE)

# SQLite date('now', '-N days') / ('now', '+N days') / ('now') → Postgres equivalents.
_DATE_NOW_OFFSET_RE = re.compile(
    r"""date\(\s*['"]now['"]\s*,\s*['"]([+-]?\d+)\s+(day|days|month|months|year|years)['"]\s*\)""",
    re.IGNORECASE,
)
_DATE_NOW_RE = re.compile(r"""date\(\s*['"]now['"]\s*\)""", re.IGNORECASE)


def _date_offset_repl(match: re.Match) -> str:
    n = int(match.group(1))
    unit = match.group(2).lower().rstrip("s")
    sign = "+" if n >= 0 else "-"
    # Cast to text so it compares cleanly with TEXT-stored ISO dates ('YYYY-MM-DD').
    return f"((CURRENT_DATE {sign} INTERVAL '{abs(n)} {unit}s')::text)"


def _translate_sql(sql: str) -> str:
    """Best-effort SQLite→Postgres SQL fixups."""
    sql = _DATETIME_NOW_RE.sub("NOW()", sql)
    sql = _DATE_NOW_OFFSET_RE.sub(_date_offset_repl, sql)
    sql = _DATE_NOW_RE.sub("(CURRENT_DATE::text)", sql)
    sql = _GLOB_RE.sub("SIMILAR TO", sql)
    # Strip PRAGMA lines (Postgres has no equivalent; they are no-ops here)
    sql = _PRAGMA_RE.sub("", sql)
    # Postgres-style placeholder swap. We do this last so '?' inside
    # column-default expressions etc. is not touched (very rare).
    sql = sql.replace("?", "%s")
    return sql


# ---------------------------------------------------------------------------
# Row normalisation — make Postgres values look like SQLite strings.
# ---------------------------------------------------------------------------

def _normalise(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, datetime):
        if v.tzinfo:
            return v.strftime("%Y-%m-%d %H:%M:%S")  # match SQLite datetime('now') default format
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict):
        # JSONB → JSON string so callers' json.loads(...) keeps working.
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return json.dumps(v, ensure_ascii=False)
    return v


class Row(dict):
    """sqlite3.Row-compatible: supports ['key'], .keys(), dict(row)."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _wrap_row(row) -> Optional[Row]:
    if row is None:
        return None
    return Row({k: _normalise(v) for k, v in row.items()})


# ---------------------------------------------------------------------------
# Cursor wrapper
# ---------------------------------------------------------------------------

class _Cursor:
    def __init__(self, raw):
        self._cur = raw

    def fetchone(self) -> Optional[Row]:
        return _wrap_row(self._cur.fetchone())

    def fetchall(self) -> list[Row]:
        return [_wrap_row(r) for r in self._cur.fetchall()]  # type: ignore[list-item]

    def fetchmany(self, size: int = -1) -> list[Row]:
        if size <= 0:
            rows = self._cur.fetchmany()
        else:
            rows = self._cur.fetchmany(size)
        return [_wrap_row(r) for r in rows]  # type: ignore[list-item]

    def __iter__(self):
        for r in self._cur:
            yield _wrap_row(r)

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    @property
    def lastrowid(self):
        # Postgres needs RETURNING; not supported here. None matches sqlite when no INSERT happened.
        return None

    @property
    def description(self):
        return self._cur.description

    def close(self):
        self._cur.close()


# ---------------------------------------------------------------------------
# Connection wrapper
# ---------------------------------------------------------------------------

class CompatConnection:
    """Mimics sqlite3.Connection. Autocommit OFF (matches sqlite3 default)."""

    def __init__(self, dsn: str):
        self._conn = psycopg.connect(dsn, row_factory=dict_row, autocommit=False)
        self._row_factory = None

    # row_factory is a no-op for compatibility — we always return Row dicts.
    @property
    def row_factory(self):
        return self._row_factory

    @row_factory.setter
    def row_factory(self, value):
        self._row_factory = value

    def execute(self, sql: str, params: Iterable[Any] = ()) -> _Cursor:
        translated = _translate_sql(sql)
        cur = self._conn.cursor()
        if params:
            cur.execute(translated, list(params))
        else:
            cur.execute(translated)
        return _Cursor(cur)

    def executemany(self, sql: str, seq_of_params: Iterable[Iterable[Any]]) -> _Cursor:
        translated = _translate_sql(sql)
        cur = self._conn.cursor()
        cur.executemany(translated, [list(p) for p in seq_of_params])
        return _Cursor(cur)

    def executescript(self, script: str) -> _Cursor:
        # psycopg can run multi-statement strings via .execute() if they are split; safest is per-statement.
        translated = _translate_sql(script)
        cur = self._conn.cursor()
        # Naively split on `;` — fine for this codebase's DDL (no functions w/ embedded `;`).
        for stmt in translated.split(";"):
            stmt = stmt.strip()
            if not stmt:
                continue
            cur.execute(stmt)
        return _Cursor(cur)

    def cursor(self) -> _Cursor:
        return _Cursor(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        self.close()


def connect(dsn: str) -> CompatConnection:
    return CompatConnection(dsn)
