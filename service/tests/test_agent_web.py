import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from ninja import db, tools
from ninja.providers.anthropic_provider import AnthropicProvider


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    """Scripted: first turn calls a tool, second turn answers."""

    def __init__(self):
        self.calls = []
        turns = [
            NS(stop_reason="tool_use", content=[
                NS(type="tool_use", id="t1", name="propose_action",
                   input={"action": "block_domain", "domain": "evil.example", "reason": "beaconing"})]),
            NS(stop_reason="end_turn", content=[NS(type="text", text="Proposed a block.")]),
        ]
        self.beta = NS(messages=NS(stream=lambda **kw: (self.calls.append(kw), FakeStream(turns.pop(0)))[1]))


def test_provider_loop_runs_tools_and_never_applies(tmp_path):
    db.init(tmp_path / "a.db")
    conn = db.connect(tmp_path / "a.db")
    client = FakeClient()
    out = AnthropicProvider("claude-opus-5-5", client=client).run(
        "sys", "patrol", tools.TOOLS, lambda n, a: tools.execute(conn, n, a))
    assert out == "Proposed a block."
    history = client.calls[1]["messages"]  # same list the loop keeps appending to
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant"]
    assert history[2]["content"][0]["tool_use_id"] == "t1"
    assert client.calls[0]["fallbacks"] == "default"
    row = conn.execute("SELECT status FROM actions").fetchone()
    assert row["status"] == "pending"


def test_missing_key_is_a_clear_error(monkeypatch):
    from ninja.providers import ProviderError
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider("claude-opus-5-5")


def test_dashboard_requires_auth_and_renders(tmp_path, monkeypatch):
    from ninja import web
    from ninja.config import Settings
    s = Settings(data_dir=tmp_path, adguard_password="pw", lan_ip="192.168.1.50", gateway_ip="192.168.1.1")
    monkeypatch.setattr(web, "settings", s)
    monkeypatch.setattr(db, "settings", s)
    db.init()
    with db.session() as conn:
        db.set_meta(conn, "router", json.dumps({"instructions": ["Router: Xfinity", "set <b>DNS</b>"]}))
        conn.execute("INSERT INTO actions (created_ts, kind, target, reason) VALUES (0, 'block_domain', 'x.example', 'why')")
    client = TestClient(web.create_app(ag=None))
    assert client.get("/").status_code == 401
    r = client.get("/", auth=("admin", "pw"))
    assert r.status_code == 200
    assert "Finish setup" in r.text and "x.example" in r.text and "&lt;b&gt;DNS" in r.text
