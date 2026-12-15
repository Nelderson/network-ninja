"""Pull AdGuard's query log into our own SQLite history."""
import re
import sqlite3
import time
from datetime import datetime

from . import db
from .adguard import AdGuard

BLOCKED_REASONS = {
    "FilteredBlackList",
    "FilteredSafeBrowsing",
    "FilteredParental",
    "FilteredInvalid",
    "FilteredBlockedService",
}

_FRACTION = re.compile(r"\.(\d+)")


def parse_time(value: str) -> float:
    """AdGuard emits RFC3339 with nanoseconds; Python wants at most microseconds."""
    value = value.replace("Z", "+00:00")
    value = _FRACTION.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), value, count=1)
    return datetime.fromisoformat(value).timestamp()


def parse_entry(e: dict) -> tuple | None:
    try:
        question = e.get("question") or {}
        qname = (question.get("unicode_name") or question.get("name") or "").rstrip(".").lower()
        if not qname:
            return None
        reason = e.get("reason") or ""
        elapsed = e.get("elapsedMs")
        return (
            parse_time(e["time"]),
            e["time"],
            e.get("client") or "unknown",
            (e.get("client_info") or {}).get("name") or None,
            qname,
            question.get("type"),
            reason,
            1 if reason in BLOCKED_REASONS else 0,
            float(elapsed) if elapsed not in (None, "") else None,
            e.get("upstream") or None,
            1 if e.get("cached") else 0,
        )
    except (KeyError, ValueError, TypeError):
        return None


INSERT = """
INSERT OR IGNORE INTO queries
  (ts, raw_time, client, client_name, qname, qtype, reason, blocked, elapsed_ms, upstream, cached)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


async def ingest_once(ag: AdGuard, conn: sqlite3.Connection, retention_hours: int,
                      page_size: int = 500, max_pages: int = 40) -> int:
    """Fetch new log entries (newest first) until we reach what we already have."""
    last = float(db.get_meta(conn, "last_query_ts") or 0)
    floor = max(last - 1, time.time() - retention_hours * 3600)  # 1s overlap; UNIQUE dedups
    rows: list[tuple] = []
    older_than = None
    for _ in range(max_pages):
        data = await ag.querylog(older_than=older_than, limit=page_size)
        entries = data.get("data") or []
        if not entries:
            break
        reached_known = False
        for e in entries:
            row = parse_entry(e)
            if row is None:
                continue
            if row[0] < floor:
                reached_known = True
                break
            rows.append(row)
        if reached_known or len(entries) < page_size:
            break
        older_than = data.get("oldest") or entries[-1].get("time")

    if rows:
        before = conn.total_changes
        conn.executemany(INSERT, rows)
        inserted = conn.total_changes - before
        db.set_meta(conn, "last_query_ts", str(max(r[0] for r in rows)))
    else:
        inserted = 0
    db.prune(conn, retention_hours)
    conn.commit()
    return inserted
