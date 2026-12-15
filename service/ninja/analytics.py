"""Read-only queries over the stored DNS history. Each returns JSON-friendly data."""
import sqlite3
import statistics
import time

MAX_ROWS = 200


def _since(hours: float) -> float:
    return time.time() - float(hours) * 3600


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _client_label(row: dict) -> str:
    return f"{row['client_name']} ({row['client']})" if row.get("client_name") else row["client"]


def overview(conn: sqlite3.Connection, hours: float = 24) -> dict:
    since = _since(hours)
    totals = conn.execute(
        "SELECT COUNT(*) AS queries, SUM(blocked) AS blocked, COUNT(DISTINCT client) AS clients, "
        "COUNT(DISTINCT qname) AS domains, AVG(CASE WHEN cached = 0 THEN elapsed_ms END) AS avg_ms "
        "FROM queries WHERE ts >= ?", (since,)).fetchone()
    top_clients = _rows(conn.execute(
        "SELECT client, MAX(client_name) AS client_name, COUNT(*) AS queries, SUM(blocked) AS blocked "
        "FROM queries WHERE ts >= ? GROUP BY client ORDER BY queries DESC LIMIT 10", (since,)))
    top_domains = _rows(conn.execute(
        "SELECT qname, COUNT(*) AS queries, COUNT(DISTINCT client) AS clients FROM queries "
        "WHERE ts >= ? AND blocked = 0 GROUP BY qname ORDER BY queries DESC LIMIT 15", (since,)))
    top_blocked = _rows(conn.execute(
        "SELECT qname, COUNT(*) AS queries, COUNT(DISTINCT client) AS clients FROM queries "
        "WHERE ts >= ? AND blocked = 1 GROUP BY qname ORDER BY queries DESC LIMIT 15", (since,)))
    q = totals["queries"] or 0
    return {
        "hours": hours,
        "queries": q,
        "blocked": totals["blocked"] or 0,
        "blocked_pct": round(100 * (totals["blocked"] or 0) / q, 1) if q else 0,
        "clients": totals["clients"],
        "unique_domains": totals["domains"],
        "avg_uncached_response_ms": round(totals["avg_ms"], 1) if totals["avg_ms"] else None,
        "top_clients": [{**c, "label": _client_label(c)} for c in top_clients],
        "top_domains": top_domains,
        "top_blocked": top_blocked,
    }


def search_queries(conn: sqlite3.Connection, hours: float = 24, domain: str | None = None,
                   client: str | None = None, blocked: bool | None = None,
                   limit: int = 50) -> list[dict]:
    sql = ("SELECT datetime(ts, 'unixepoch', 'localtime') AS time, client, client_name, qname, "
           "qtype, reason, blocked, elapsed_ms, upstream FROM queries WHERE ts >= ?")
    args: list = [_since(hours)]
    if domain:
        sql += " AND qname LIKE ?"
        args.append(f"%{domain.lower()}%")
    if client:
        sql += " AND (client = ? OR client_name LIKE ?)"
        args += [client, f"%{client}%"]
    if blocked is not None:
        sql += " AND blocked = ?"
        args.append(1 if blocked else 0)
    sql += " ORDER BY ts DESC LIMIT ?"
    args.append(min(int(limit), MAX_ROWS))
    return _rows(conn.execute(sql, args))


def client_activity(conn: sqlite3.Connection, client: str, hours: float = 24) -> dict:
    since = _since(hours)
    match = "(client = ? OR client_name LIKE ?)"
    args = (client, f"%{client}%")
    summary = conn.execute(
        f"SELECT COUNT(*) AS queries, SUM(blocked) AS blocked, MIN(ts) AS first, MAX(ts) AS last "
        f"FROM queries WHERE ts >= ? AND {match}", (since, *args)).fetchone()
    domains = _rows(conn.execute(
        f"SELECT qname, COUNT(*) AS queries, SUM(blocked) AS blocked FROM queries "
        f"WHERE ts >= ? AND {match} GROUP BY qname ORDER BY queries DESC LIMIT 30", (since, *args)))
    hourly = _rows(conn.execute(
        f"SELECT strftime('%Y-%m-%d %H:00', ts, 'unixepoch', 'localtime') AS hour, COUNT(*) AS queries "
        f"FROM queries WHERE ts >= ? AND {match} GROUP BY hour ORDER BY hour", (since, *args)))
    return {"client": client, "hours": hours, "queries": summary["queries"],
            "blocked": summary["blocked"] or 0, "top_domains": domains, "hourly": hourly}


def timeline(conn: sqlite3.Connection, hours: float = 24, bucket_minutes: int = 60,
             client: str | None = None) -> list[dict]:
    bucket = max(1, int(bucket_minutes)) * 60
    sql = (f"SELECT datetime((CAST(ts AS INTEGER) / {bucket}) * {bucket}, 'unixepoch', 'localtime') AS bucket, "
           "COUNT(*) AS queries, SUM(blocked) AS blocked, "
           "ROUND(AVG(CASE WHEN cached = 0 THEN elapsed_ms END), 1) AS avg_ms "
           "FROM queries WHERE ts >= ?")
    args: list = [_since(hours)]
    if client:
        sql += " AND (client = ? OR client_name LIKE ?)"
        args += [client, f"%{client}%"]
    sql += " GROUP BY bucket ORDER BY bucket"
    return _rows(conn.execute(sql, args))


def new_domains(conn: sqlite3.Connection, hours: float = 6, limit: int = 50) -> list[dict]:
    """Domains seen in the window that never appeared earlier in retained history."""
    since = _since(hours)
    return _rows(conn.execute(
        "SELECT qname, COUNT(*) AS queries, GROUP_CONCAT(DISTINCT COALESCE(client_name, client)) AS clients, "
        "MAX(blocked) AS blocked FROM queries WHERE ts >= ? AND qname NOT IN "
        "(SELECT DISTINCT qname FROM queries WHERE ts < ?) "
        "GROUP BY qname ORDER BY queries DESC LIMIT ?", (since, since, min(int(limit), MAX_ROWS))))


def dns_health(conn: sqlite3.Connection, hours: float = 24) -> dict:
    since = _since(hours)
    probes = _rows(conn.execute(
        "SELECT kind, target, COUNT(*) AS checks, SUM(1 - ok) AS failures, "
        "ROUND(AVG(latency_ms), 1) AS avg_ms, ROUND(MAX(latency_ms), 1) AS max_ms "
        "FROM probes WHERE ts >= ? GROUP BY kind, target", (since,)))
    failures = _rows(conn.execute(
        "SELECT datetime(ts, 'unixepoch', 'localtime') AS time, target, detail FROM probes "
        "WHERE ts >= ? AND ok = 0 ORDER BY ts DESC LIMIT 50", (since,)))
    upstreams = _rows(conn.execute(
        "SELECT upstream, COUNT(*) AS queries, ROUND(AVG(elapsed_ms), 1) AS avg_ms, "
        "ROUND(MAX(elapsed_ms), 1) AS max_ms FROM queries "
        "WHERE ts >= ? AND cached = 0 AND upstream IS NOT NULL GROUP BY upstream", (since,)))
    return {"hours": hours, "probes": probes, "recent_failures": failures, "upstreams": upstreams}


def anomalies(conn: sqlite3.Connection, hours: float = 6) -> dict:
    """Cheap heuristics computed in code, so the agent starts from signals, not raw logs."""
    since = _since(hours)
    findings: list[dict] = []

    new_clients = _rows(conn.execute(
        "SELECT client, MAX(client_name) AS client_name, COUNT(*) AS queries FROM queries "
        "WHERE ts >= ? AND client NOT IN (SELECT DISTINCT client FROM queries WHERE ts < ?) "
        "GROUP BY client", (since, since)))
    has_baseline = conn.execute("SELECT 1 FROM queries WHERE ts < ? LIMIT 1", (since,)).fetchone()
    if has_baseline:
        for c in new_clients:
            findings.append({"type": "new_device", "detail": f"{_client_label(c)} first seen, {c['queries']} queries"})

    # Per-client hourly spikes vs. that client's own median hour.
    rows = _rows(conn.execute(
        "SELECT client, MAX(client_name) AS client_name, CAST(ts / 3600 AS INTEGER) AS h, COUNT(*) AS n "
        "FROM queries GROUP BY client, h"))
    by_client: dict[str, list[dict]] = {}
    for r in rows:
        by_client.setdefault(r["client"], []).append(r)
    window_start_hour = int(since // 3600)
    for client, hrs in by_client.items():
        if len(hrs) < 6:
            continue
        median = statistics.median(r["n"] for r in hrs)
        for r in hrs:
            if r["h"] >= window_start_hour and r["n"] > max(50, 5 * median):
                findings.append({
                    "type": "query_spike",
                    "detail": f"{_client_label(r)} made {r['n']} queries in one hour (usual ~{int(median)})",
                    "hour": time.strftime("%Y-%m-%d %H:00", time.localtime(r["h"] * 3600)),
                })

    # Same domain blocked repeatedly for one device = something persistently phoning home.
    for r in _rows(conn.execute(
            "SELECT client, MAX(client_name) AS client_name, qname, COUNT(*) AS n FROM queries "
            "WHERE ts >= ? AND blocked = 1 GROUP BY client, qname HAVING n >= 200 "
            "ORDER BY n DESC LIMIT 10", (since,))):
        findings.append({"type": "persistent_blocked", "detail": f"{_client_label(r)} tried blocked {r['qname']} {r['n']} times"})

    # Probe failures.
    for r in _rows(conn.execute(
            "SELECT target, SUM(1 - ok) AS failures, COUNT(*) AS checks FROM probes "
            "WHERE ts >= ? GROUP BY target HAVING failures > 0", (since,))):
        findings.append({"type": "probe_failures", "detail": f"{r['target']}: {r['failures']}/{r['checks']} checks failed"})

    # Slow DNS.
    slow = conn.execute(
        "SELECT AVG(elapsed_ms) AS avg_ms, COUNT(*) AS n FROM queries "
        "WHERE ts >= ? AND cached = 0 AND elapsed_ms IS NOT NULL", (since,)).fetchone()
    if slow["n"] and slow["avg_ms"] and slow["avg_ms"] > 150:
        findings.append({"type": "slow_dns", "detail": f"Average uncached lookup took {slow['avg_ms']:.0f} ms"})

    return {"hours": hours, "has_baseline": bool(has_baseline), "findings": findings}
