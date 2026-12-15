"""Small LAN dashboard: status, router setup, pending approvals, and asking an AI agent."""
import asyncio
import html
import json
import secrets
import time

from fastapi import Depends, FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import actions, agent, analytics, briefing, db
from .adguard import AdGuard
from .config import settings
from .providers import ProviderError

security = HTTPBasic(realm="Network Ninja")


def _auth(creds: HTTPBasicCredentials = Depends(security)) -> None:
    ok_user = secrets.compare_digest(creds.username.encode(), settings.adguard_user.encode())
    ok_pass = secrets.compare_digest(creds.password.encode(), settings.adguard_password.encode())
    if not (ok_user and ok_pass):
        raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Basic"})


e = lambda v: html.escape(str(v if v is not None else ""))  # noqa: E731

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1b1f24;--muted:#5d6670;--line:#e2e5e9;--accent:#2563eb;--ok:#15803d;--bad:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#0f1216;--card:#171b21;--fg:#e6e9ed;--muted:#9aa4af;--line:#28303a;--accent:#60a5fa;--ok:#4ade80;--bad:#f87171}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 12px}
.muted{color:var(--muted)}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:16px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}.stat b{display:block;font-size:22px}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
pre{white-space:pre-wrap;margin:0;font:13.5px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace}
button{font:inherit;padding:6px 12px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}button.ok{color:var(--ok)}button.bad{color:var(--bad)}
textarea{width:100%;font:inherit;padding:8px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}
a{color:var(--accent)}code{font:13.5px ui-monospace,Menlo,monospace}form.inline{display:inline}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}details summary{cursor:pointer}
"""


def _page(body: str) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><html><head><meta charset=utf-8>"
                        f"<meta name=viewport content='width=device-width,initial-scale=1'>"
                        f"<title>Network Ninja</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")


def create_app(ag: AdGuard) -> FastAPI:
    app = FastAPI(title="Network Ninja", dependencies=[Depends(_auth)])

    @app.get("/", response_class=HTMLResponse)
    def index(answer: int | None = None):
        with db.session() as conn:
            ov = analytics.overview(conn, 24)
            pending = actions.list_actions(conn, "pending")
            recent = actions.list_actions(conn, None, limit=10)
            reports = [dict(r) for r in conn.execute(
                "SELECT id, datetime(ts,'unixepoch','localtime') AS time, kind, prompt, content "
                "FROM reports ORDER BY id DESC LIMIT 6")]
            router_info = json.loads(db.get_meta(conn, "router") or "{}")

        parts = ["<h1>Network Ninja</h1>",
                 f"<div class=muted>DNS server {e(settings.lan_ip or '?')} · router {e(settings.gateway_ip or '?')} · "
                 f"{settings.retention_hours}h history · AI: "
                 f"{e(settings.ai_provider if settings.ai_enabled else 'your own agent')}</div>"]

        parts.append("<div class='card stats'>" + "".join(
            f"<div class=stat><span class=muted>{label}</span><b>{e(val)}</b></div>" for label, val in [
                ("Queries (24h)", f"{ov['queries']:,}"), ("Blocked", f"{ov['blocked_pct']}%"),
                ("Devices", ov["clients"] or 0),
                ("Avg lookup", f"{ov['avg_uncached_response_ms']} ms" if ov["avg_uncached_response_ms"] else "-")])
            + "</div>")

        if ov["queries"] == 0 and router_info:
            parts.append("<div class=card><h2>Finish setup: point your router at Network Ninja</h2>"
                         f"<pre>{e(chr(10).join(router_info.get('instructions', [])))}</pre></div>")

        rows = "".join(
            f"<tr><td>#{a['id']}</td><td><b>{e(a['kind'].replace('_', ' '))}</b><br>{e(a['target'])}</td>"
            f"<td>{e(a['reason'])}</td><td class=row>"
            f"<form class=inline method=post action='/actions/{a['id']}/approve'><button class='ok'>Approve</button></form>"
            f"<form class=inline method=post action='/actions/{a['id']}/reject'><button class='bad'>Reject</button></form>"
            f"</td></tr>" for a in pending)
        parts.append("<div class=card><h2>Waiting for your approval</h2>"
                     + (f"<table>{rows}</table>" if rows else "<span class=muted>Nothing pending.</span>") + "</div>")

        if settings.ai_enabled:
            parts.append("<div class=card><h2>Ask the ninja</h2><form method=post action='/ask'>"
                         "<textarea name=question rows=3 placeholder='Why was the internet slow last night? "
                         "What is my TV talking to?'></textarea><div class=row style='margin-top:8px'>"
                         "<button class=primary>Ask</button><span class=muted>Takes up to a minute.</span></div></form>"
                         "<form method=post action='/patrol' style='margin-top:8px'><button>Run a patrol now</button></form></div>")
        else:
            parts.append(
                "<div class=card><h2>Ask your AI agent</h2>"
                "<p style='margin-top:0'>Use the agent you already have (Claude Code, Codex or Gemini CLI). "
                "On the machine running Network Ninja, in the <code>network-ninja</code> folder:</p>"
                "<pre>./ninja agent \"why was the internet slow last night?\"\n"
                ".\\ninja.cmd agent \"...\"        (Windows)</pre>"
                "<p class=muted>It opens your agent with a briefing and the commands it needs. It can propose "
                "blocks, but nothing changes until you say yes. Using a chat app instead? "
                "<a href='/briefing.txt'>Copy this briefing</a> into it.</p>"
                "<form method=post action='/patrol'><button>Run a check now</button></form></div>")

        for r in reports:
            open_attr = " open" if (answer and r["id"] == answer) or r is reports[0] else ""
            title = ("Patrol report" if settings.ai_enabled else "Automatic check") if r["kind"] == "patrol" else f"Q: {r['prompt'][:90]}"
            parts.append(f"<div class=card><details{open_attr}><summary><b>{e(title)}</b> "
                         f"<span class=muted>{e(r['time'])}</span></summary><pre style='margin-top:12px'>"
                         f"{e(r['content'])}</pre></details></div>")

        history = [a for a in recent if a["status"] != "pending"]
        if history:
            parts.append("<div class=card><h2>Action history</h2><table>" + "".join(
                f"<tr><td>#{a['id']}</td><td>{e(a['kind'])} {e(a['target'])}</td><td>{e(a['status'])}</td>"
                f"<td class=muted>{e(a['result'])}</td></tr>" for a in history) + "</table></div>")
        return _page("".join(parts))

    @app.post("/actions/{action_id}/{decision}")
    async def decide(action_id: int, decision: str):
        if decision not in ("approve", "reject"):
            raise HTTPException(404)
        conn = db.connect()
        try:
            await actions.decide(conn, ag, action_id, decision == "approve")
        except ValueError as err:
            raise HTTPException(404, str(err)) from err
        finally:
            conn.close()
        return RedirectResponse("/", status_code=303)

    async def _run_agent(fn, *args) -> RedirectResponse:
        try:
            await asyncio.to_thread(fn, *args)
        except ProviderError as err:
            with db.session() as conn:
                conn.execute("INSERT INTO reports (ts, kind, prompt, content) VALUES (?, 'ask', ?, ?)",
                             (time.time(), " ".join(map(str, args)) or fn.__name__, f"Error: {err}"))
        with db.session() as conn:
            last = conn.execute("SELECT MAX(id) AS id FROM reports").fetchone()["id"]
        return RedirectResponse(f"/?answer={last}", status_code=303)

    @app.post("/ask")
    async def ask(question: str = Form(...)):
        question = question.strip()
        if not question:
            return RedirectResponse("/", status_code=303)
        return await _run_agent(agent.ask, question[:2000])

    @app.post("/patrol")
    async def patrol():
        return await _run_agent(agent.patrol)

    @app.get("/api/overview")
    def api_overview(hours: float = 24):
        with db.session() as conn:
            return analytics.overview(conn, hours)

    @app.get("/briefing.txt", response_class=PlainTextResponse)
    def briefing_txt(q: str = "", hours: float | None = None):
        return briefing.build(q[:2000], hours, runner="./ninja", chat=True)

    @app.get("/api/actions")
    def api_actions(status: str | None = "pending"):
        with db.session() as conn:
            return actions.list_actions(conn, status)

    return app
