"""`ninja` command (run inside the container: docker compose exec ninja ninja <cmd>)."""
import argparse
import asyncio
import json
import sys

from . import db
from .config import settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ninja", description="Network Ninja")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the service (default container command)")
    sub.add_parser("status", help="exit 0 once first-run setup is done")
    r = sub.add_parser("router", help="detect your router and print DNS setup steps")
    r.add_argument("--json", action="store_true")
    t = sub.add_parser("tool", help="run an investigation tool (no name = list them); args are key=value")
    t.add_argument("name", nargs="?")
    t.add_argument("args", nargs="*")
    pr = sub.add_parser("prompt", help="print a briefing for your own AI agent (Claude Code, Codex, ...)")
    pr.add_argument("--hours", type=float)
    pr.add_argument("--chat", action="store_true", help="for chat apps that can't run commands")
    pr.add_argument("--runner", default="./ninja", help="how the agent invokes this CLI on the host")
    pr.add_argument("question", nargs="*")
    a = sub.add_parser("ask", help="ask the built-in AI (needs AI_PROVIDER + API key)")
    a.add_argument("question", nargs="+")
    pt = sub.add_parser("patrol", help="run a patrol now and print the report")
    pt.add_argument("--hours", type=float)
    ac = sub.add_parser("actions", help="list proposed actions")
    ac.add_argument("--all", action="store_true")
    for name in ("approve", "reject"):
        sub.add_parser(name, help=f"{name} a proposed action").add_argument("id", type=int)
    args = p.parse_args(argv)

    if args.cmd == "serve":
        from .service import run
        asyncio.run(run())
        return 0

    db.init()

    if args.cmd == "status":
        with db.session() as conn:
            ready = db.get_meta(conn, "ready_ts")
        print("ready" if ready else "starting")
        return 0 if ready else 1

    if args.cmd == "router":
        from .router import detect
        info = detect(settings.gateway_ip, settings.lan_ip)
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            seen = f" (page title: {info['page_title']!r})" if info["page_title"] else ""
            print(f"Gateway {info['gateway'] or '?'}: {'reachable' if info['reachable'] else 'no web UI found'}{seen}")
            print(f"Match confidence: {info['confidence']}\n")
            print("\n".join(info["instructions"]))
        return 0

    if args.cmd == "tool":
        return _tool(args.name, args.args)

    if args.cmd == "prompt":
        from . import briefing
        print(briefing.build(" ".join(args.question), args.hours, args.runner, args.chat), end="")
        return 0

    if args.cmd == "ask" and not settings.ai_enabled:
        print('Built-in AI is off. Ask with your own agent instead: ./ninja agent "your question"\n'
              "(or set AI_PROVIDER=anthropic and ANTHROPIC_API_KEY in .env).", file=sys.stderr)
        return 1

    if args.cmd in ("ask", "patrol"):
        from . import agent
        from .providers import ProviderError
        try:
            out = agent.ask(" ".join(args.question)) if args.cmd == "ask" else agent.patrol(args.hours)
        except ProviderError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(out)
        return 0

    from . import actions
    with db.session() as conn:
        if args.cmd == "actions":
            for row in actions.list_actions(conn, None if args.all else "pending"):
                print(f"#{row['id']} [{row['status']}] {row['kind']} {row['target']}\n    {row['reason']}")
            return 0
        from .adguard import AdGuard

        async def go():
            ag = AdGuard(settings.adguard_url, settings.adguard_user, settings.adguard_password)
            try:
                return await actions.decide(conn, ag, args.id, args.cmd == "approve")
            finally:
                await ag.close()
        print(json.dumps(asyncio.run(go())))
    return 0


def _coerce(spec: dict, raw: str):
    kind = spec.get("type")
    if kind == "integer":
        return int(raw)
    if kind == "number":
        return float(raw)
    if kind == "boolean":
        if raw.lower() in ("true", "yes", "1"):
            return True
        if raw.lower() in ("false", "no", "0"):
            return False
        raise ValueError("expected true or false")
    return raw


def _tool(name: str | None, pairs: list[str]) -> int:
    from . import tools
    from .briefing import command_reference
    if not name:
        print(command_reference("ninja"))
        return 0
    tool = tools.BY_NAME.get(name)
    if tool is None:
        print(f"error: unknown tool {name!r}. Run 'ninja tool' to list them.", file=sys.stderr)
        return 2
    args = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        spec = tool.input_schema["properties"].get(key)
        if not sep or spec is None:
            print(f"error: expected key=value with key in {sorted(tool.input_schema['properties'])}, "
                  f"got {pair!r}", file=sys.stderr)
            return 2
        try:
            args[key] = _coerce(spec, raw)
        except ValueError as e:
            print(f"error: {key}: {e}", file=sys.stderr)
            return 2
    with db.session() as conn:
        out, is_error = tools.execute(conn, name, args)
    if is_error:
        print(f"error: {out}", file=sys.stderr)
        return 2
    print(json.dumps(json.loads(out), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
