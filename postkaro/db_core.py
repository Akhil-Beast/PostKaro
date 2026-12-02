"""Core SQLite connection and execution primitives."""
import sqlite3
from datetime import datetime, timezone

from . import paths
from .db_schema import ensure_schema

_ready = set()


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if dt else None


def parse(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(timezone.utc)


def connect():
    """A new connection (the caller closes it). The tables are made once per database file."""
    path = paths.db_path()
    fresh = str(path) not in _ready or not path.exists()
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    if fresh:
        ensure_schema(con)
        _ready.add(str(path))
    return con


def rows(sql, args=()):
    con = connect()
    try:
        with con:
            return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def one(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    con = connect()
    try:
        with con:
            return con.execute(sql, args).lastrowid
    finally:
        con.close()
