import asyncio
import json
import time

import pytest

from ninja import actions, analytics, db, ingest, tools
from ninja.router.catalog import GENERIC
from ninja.router.fingerprint import Evidence, identify, render


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "t.db"
    db.init(path)
    c = db.connect(path)
    yield c
    c.close()


def _entry(t: float, client="192.168.1.20", name="example.com", reason="NotFilteredNotFound",
           elapsed="12.5", cached=False):
    iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int((t % 1) * 1e9):09d}Z"
    return {"time": iso, "client": client, "client_info": {"name": "tv"},
            "question": {"name": name, "type": "A"}, "reason": reason,
            "elapsedMs": elapsed, "upstream": "https://dns.quad9.net:443/dns-query", "cached": cached}


def test_parse_time_handles_nanoseconds():
    assert ingest.parse_time("2026-12-15T10:00:00.123456789-05:00") == pytest.approx(1797346800.123456)
    assert ingest.parse_time("2026-12-15T15:00:00Z") == 1797346800.0


def test_parse_entry_marks_blocked():
    row = ingest.parse_entry(_entry(time.time(), name="Ads.Example.com.", reason="FilteredBlackList"))
    assert row[4] == "ads.example.com" and row[7] == 1
    assert ingest.parse_entry({"time": "bad"}) is None


class FakeAdGuard:
    def __init__(self, entries):
        self.entries = sorted(entries, key=lambda e: e["time"], reverse=True)
        self.rules: list[str] = []

    async def querylog(self, older_than=None, limit=500):
        items = [e for e in self.entries if older_than is None or e["time"] < older_than][:limit]
        return {"data": items, "oldest": items[-1]["time"] if items else ""}

    async def user_rules(self):
        return list(self.rules)

    async def set_user_rules(self, rules):
        self.rules = list(rules)


def test_ingest_is_incremental_and_dedups(conn):
    now = time.time()
    ag = FakeAdGuard([_entry(now - i) for i in range(1200)])
    assert asyncio.run(ingest.ingest_once(ag, conn, 72, page_size=500)) == 1200
    ag.entries.insert(0, _entry(now + 5, name="new.example.org"))
    assert asyncio.run(ingest.ingest_once(ag, conn, 72, page_size=500)) == 1


def _seed(conn):
    now = time.time()
    rows = []
    for h in range(1, 30):  # baseline: tv makes ~10 queries/hour
        for i in range(10):
            rows.append(_entry(now - h * 3600 - i, name="netflix.com"))
    for i in range(400):  # spike + persistent blocked tracker in the last hour
        rows.append(_entry(now - 60 - i, name="tracker.bad.example", reason="FilteredBlackList"))
    rows.append(_entry(now - 30, client="192.168.1.99", name="brand-new.example"))
    conn.executemany(ingest.INSERT, [ingest.parse_entry(r) for r in rows])
    conn.commit()


def test_overview_and_anomalies(conn):
    _seed(conn)
    ov = analytics.overview(conn, 24)
    assert ov["clients"] == 2 and ov["top_blocked"][0]["qname"] == "tracker.bad.example"
    kinds = {f["type"] for f in analytics.anomalies(conn, 2)["findings"]}
    assert {"new_device", "query_spike", "persistent_blocked"} <= kinds
    assert analytics.new_domains(conn, 2)[0]["qname"] in {"tracker.bad.example", "brand-new.example"}


def test_tools_validate_and_execute(conn):
    _seed(conn)
    out, err = tools.execute(conn, "search_queries", {"domain": "tracker", "limit": 3})
    assert not err and len(json.loads(out)) == 3
    assert tools.execute(conn, "search_queries", {"limit": "3"})[1]
    assert tools.execute(conn, "device_activity", {})[1]
    assert tools.execute(conn, "nope", {})[1]


def test_propose_then_approve_applies_rule(conn):
    out, err = tools.execute(conn, "propose_action", {
        "action": "block_domain", "domain": "Tracker.Bad.Example.", "reason": "400 hits/hour"})
    assert not err
    action_id = json.loads(out)["id"]
    assert tools.execute(conn, "propose_action", {
        "action": "block_domain", "domain": "not a domain", "reason": "x"})[1]
    ag = FakeAdGuard([])
    assert ag.rules == []  # nothing applied until a human decides
    result = asyncio.run(actions.decide(conn, ag, action_id, approve=True))
    assert result["status"] == "applied" and ag.rules == ["||tracker.bad.example^"]
    # Deciding again is a no-op.
    assert asyncio.run(actions.decide(conn, ag, action_id, approve=False))["status"] == "applied"


def test_unblock_removes_or_allowlists(conn):
    ag = FakeAdGuard([])
    ag.rules = ["||a.example^"]
    for d in ("a.example", "b.example"):
        aid = actions.propose(conn, "unblock_domain", d, "false positive")["id"]
        asyncio.run(actions.decide(conn, ag, aid, approve=True))
    assert ag.rules == ["@@||b.example^"]


@pytest.mark.parametrize("ev,expected", [
    (Evidence(True, title="Xfinity"), "xfinity"),
    (Evidence(True, title="Verizon Router", final_url="https://192.168.1.1/#/login"), "verizon_fios"),
    (Evidence(True, title="ASUS Login", server="httpd/2.0"), "asus"),
    (Evidence(True, title="Login", body="... tplinkwifi.net ..."), "tplink"),
    (Evidence(True, title="Login", body="pattern attribute"), "generic"),  # no false 'att' match
])
def test_router_identify(ev, expected):
    assert identify(ev)[0].id == expected


def test_render_fills_ip():
    text = "\n".join(render(GENERIC, "192.168.1.50", "192.168.1.1"))
    assert "192.168.1.50" in text and "http://192.168.1.1" in text and "{" not in text
