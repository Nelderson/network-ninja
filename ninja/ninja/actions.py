"""Advise-then-confirm: the agent can only *propose* changes; a human applies them."""
import re
import sqlite3
import time

from .adguard import AdGuard

KINDS = {
    "block_domain": "Block a domain (and its subdomains) for every device",
    "unblock_domain": "Unblock / allowlist a domain for every device",
}

_DOMAIN = re.compile(r"^(?=.{1,253}$)(?!-)([a-z0-9-]{1,63}(?<!-)\.)+[a-z]{2,63}$")


def normalize_domain(value: str) -> str:
    d = value.strip().lower().rstrip(".")
    d = re.sub(r"^(\|\||@@\|\||\*\.)", "", d).rstrip("^")
    if not _DOMAIN.match(d):
        raise ValueError(f"not a valid domain: {value!r}")
    return d


def propose(conn: sqlite3.Connection, kind: str, target: str, reason: str) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown action {kind!r}; expected one of {sorted(KINDS)}")
    target = normalize_domain(target)
    existing = conn.execute(
        "SELECT id FROM actions WHERE kind = ? AND target = ? AND status = 'pending'",
        (kind, target)).fetchone()
    if existing:
        return {"id": existing["id"], "status": "already pending"}
    cur = conn.execute(
        "INSERT INTO actions (created_ts, kind, target, reason) VALUES (?, ?, ?, ?)",
        (time.time(), kind, target, reason.strip()[:1000]))
    conn.commit()
    return {"id": cur.lastrowid, "status": "pending - waiting for the user to approve"}


def list_actions(conn: sqlite3.Connection, status: str | None = "pending", limit: int = 50) -> list[dict]:
    sql = ("SELECT id, datetime(created_ts, 'unixepoch', 'localtime') AS created, kind, target, "
           "reason, status, result FROM actions")
    args: list = []
    if status:
        sql += " WHERE status = ?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


async def _apply(ag: AdGuard, kind: str, domain: str) -> str:
    rules = await ag.user_rules()
    block, allow = f"||{domain}^", f"@@||{domain}^"
    if kind == "block_domain":
        rules = [r for r in rules if r != allow]
        if block not in rules:
            rules.append(block)
        msg = f"added rule {block}"
    else:
        if block in rules:
            rules = [r for r in rules if r != block]
            msg = f"removed rule {block}"
        else:
            if allow not in rules:
                rules.append(allow)
            msg = f"added allowlist rule {allow}"
    await ag.set_user_rules(rules)
    return msg


async def decide(conn: sqlite3.Connection, ag: AdGuard, action_id: int, approve: bool) -> dict:
    row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
    if not row:
        raise ValueError(f"no action #{action_id}")
    if row["status"] != "pending":
        return {"id": action_id, "status": row["status"], "result": row["result"]}
    if approve:
        try:
            result, status = await _apply(ag, row["kind"], row["target"]), "applied"
        except Exception as e:  # noqa: BLE001 - surface any AdGuard failure to the user
            result, status = f"{type(e).__name__}: {e}", "failed"
    else:
        result, status = "rejected by user", "rejected"
    conn.execute("UPDATE actions SET status = ?, decided_ts = ?, result = ? WHERE id = ?",
                 (status, time.time(), result, action_id))
    conn.commit()
    return {"id": action_id, "status": status, "result": result}
