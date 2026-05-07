"""Sync SQLite helpers; called inside `asyncio.to_thread()` from tool execute fns."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from pipeline.db import get_connection


def query_all(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    conn = get_connection()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    conn = get_connection()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def parse_json_field(row: sqlite3.Row, field: str) -> Any:
    raw = row[field] if field in row.keys() else None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
