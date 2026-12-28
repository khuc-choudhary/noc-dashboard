"""SQLite tables and a small helper for running queries."""
import sqlite3
import time
from contextlib import contextmanager

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,                      -- http, port or ping
    target TEXT NOT NULL,                    -- URL or host name
    port INTEGER,
    priority TEXT NOT NULL DEFAULT 'P2',     -- P1 is the most urgent
    status TEXT NOT NULL DEFAULT 'NEW',      -- NEW, UP, FAILING or DOWN
    fail_count INTEGER NOT NULL DEFAULT 0,
    first_fail_at INTEGER,
    last_checked INTEGER,
    last_ms INTEGER,
    last_error TEXT
);
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY,
    service_id INTEGER NOT NULL,
    at INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    ms INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS checks_by_service ON checks (service_id, at);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY,
    service_id INTEGER,
    service_name TEXT NOT NULL,
    priority TEXT NOT NULL,
    cause TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',     -- OPEN, ACKNOWLEDGED or RESOLVED
    opened_at INTEGER NOT NULL,
    resolved_at INTEGER
);
CREATE TABLE IF NOT EXISTS ticket_events (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    at INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS laptop_stats (
    at INTEGER NOT NULL, cpu REAL, memory REAL, disk REAL
);
"""

STARTER_SERVICES = [
    ("Google", "http", "https://www.google.com", None, "P2"),
    ("GitHub", "http", "https://github.com", None, "P1"),
    ("Wikipedia", "http", "https://www.wikipedia.org", None, "P3"),
    ("Google DNS", "ping", "8.8.8.8", None, "P1"),
    ("Cloudflare DNS", "port", "1.1.1.1", 53, "P2"),
]


@contextmanager
def connect():
    """Open the database, save if all went well, and always close it."""
    con = sqlite3.connect(config.DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def setup():
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        is_new = not con.execute(
            "SELECT 1 FROM sqlite_master WHERE name='services'").fetchone()
        con.executescript(SCHEMA)
        if is_new:
            con.executemany(
                "INSERT INTO services (name, kind, target, port, priority) "
                "VALUES (?,?,?,?,?)", STARTER_SERVICES)


def add_event(con, ticket_id, text):
    con.execute("INSERT INTO ticket_events (ticket_id, at, text) VALUES (?,?,?)",
                (ticket_id, int(time.time()), text))
