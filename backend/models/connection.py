"""SQLite connection and transaction helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "pymentor.db"


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve database file path from explicit argument, env var, or default."""
    if db_path is not None:
        return Path(db_path)
    env_path = os.getenv("PYMENTOR_DB_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys and Row factory enabled."""
    target = resolve_db_path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run operations inside an atomic SQLite transaction."""
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN;")
        yield conn
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
