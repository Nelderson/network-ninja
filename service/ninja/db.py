"""SQLite store for DNS history, probe results, proposed actions and reports."""
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    raw_time TEXT NOT NULL,
    client TEXT NOT NULL,
    client_name TEXT,
    qname TEXT NOT NULL,
    qtype TEXT,
    reason TEXT,
    blocked INTEGER NOT NULL DEFAULT 0,
    elapsed_ms REAL,
    upstream TEXT,
    cached INTEGER NOT NULL DEFAULT 0,
    UNIQUE (raw_time, client, qname, qtype)
);
CREATE INDEX IF NOT EXISTS idx_queries_ts ON queries (ts);
CREATE INDEX IF NOT EXISTS idx_queries_client_ts ON queries (client, ts);
CREATE INDEX IF NOT EXISTS idx_queries_qname ON queries (qname);

CREATE TABLE IF NOT EXISTS probes (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- dns | tcp
    target TEXT NOT NULL,
    ok INTEGER NOT NULL,
    latency_ms REAL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_probes_ts ON probes (ts);

CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY,
    created_ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- block_domain | unblock_domain
    target TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | applied | rejected | failed
    decided_ts REAL,
    result TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- patrol | ask
    prompt TEXT,
    content TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def session(path: Path | None = None):
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init(path: Path | None = None) -> None:
    with session(path) as conn:
        conn.executescript(SCHEMA)


def prune(conn: sqlite3.Connection, retention_hours: int) -> None:
    cutoff = time.time() - retention_hours * 3600
    conn.execute("DELETE FROM queries WHERE ts < ?", (cutoff,))
    conn.execute("DELETE FROM probes WHERE ts < ?", (cutoff,))


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
