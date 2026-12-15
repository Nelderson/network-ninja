"""Provider-neutral tool definitions for the agent.

Every tool is read-only except `propose_action`, which only queues a suggestion
for the user to approve. The agent cannot change the network on its own.
"""
import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable

from . import actions, analytics

HOURS = {"type": "number", "minimum": 0.25, "maximum": 720,
         "description": "How many hours back to look."}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: Callable[..., Any]


def _schema(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [],
            "additionalProperties": False}


TOOLS: list[Tool] = [
    Tool("network_overview",
         "Totals for the window: query count, block rate, device count, average DNS latency, "
         "busiest devices, most-queried and most-blocked domains. Start here.",
         _schema({"hours": HOURS}),
         lambda conn, hours=24: analytics.overview(conn, hours)),
    Tool("find_anomalies",
         "Precomputed signals for the window: new devices, per-device query spikes, domains a "
         "device keeps retrying after being blocked, failed health probes, slow DNS.",
         _schema({"hours": HOURS}),
         lambda conn, hours=6: analytics.anomalies(conn, hours)),
    Tool("search_queries",
         "Raw DNS queries, newest first, filtered by domain substring, device (IP or name), "
         "and/or blocked status.",
         _schema({"hours": HOURS,
                  "domain": {"type": "string", "description": "Substring of the domain name."},
                  "client": {"type": "string", "description": "Device IP or part of its name."},
                  "blocked": {"type": "boolean"},
                  "limit": {"type": "integer", "minimum": 1, "maximum": 200}}),
         lambda conn, **kw: analytics.search_queries(conn, **kw)),
    Tool("device_activity",
         "One device's behaviour: query/block totals, top domains, and queries per hour.",
         _schema({"client": {"type": "string", "description": "Device IP or part of its name."},
                  "hours": HOURS}, ["client"]),
         lambda conn, client, hours=24: analytics.client_activity(conn, client, hours)),
    Tool("query_timeline",
         "Query volume, blocks and average latency bucketed over time, for spotting when "
         "something started. Optionally for one device.",
         _schema({"hours": HOURS,
                  "bucket_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
                  "client": {"type": "string"}}),
         lambda conn, **kw: analytics.timeline(conn, **kw)),
    Tool("new_domains",
         "Domains first seen in the window that never appeared earlier in retained history.",
         _schema({"hours": HOURS, "limit": {"type": "integer", "minimum": 1, "maximum": 200}}),
         lambda conn, **kw: analytics.new_domains(conn, **kw)),
    Tool("dns_health",
         "Health-probe results (AdGuard, a public resolver, internet reachability, the router) "
         "plus per-upstream DNS latency. Use to separate local, router and ISP problems.",
         _schema({"hours": HOURS}),
         lambda conn, hours=24: analytics.dns_health(conn, hours)),
    Tool("list_actions",
         "Actions you have proposed and their status (pending, applied, rejected, failed).",
         _schema({"status": {"type": "string",
                             "enum": ["pending", "applied", "rejected", "failed"]}}),
         lambda conn, status=None: actions.list_actions(conn, status)),
    Tool("propose_action",
         "Suggest a change for the user to approve. Nothing happens until they confirm in the "
         "dashboard. Use sparingly, only with clear evidence, and explain the evidence in `reason`.",
         _schema({"action": {"type": "string", "enum": sorted(actions.KINDS)},
                  "domain": {"type": "string"},
                  "reason": {"type": "string",
                             "description": "Evidence and expected impact, in plain language."}},
                 ["action", "domain", "reason"]),
         lambda conn, action, domain, reason: actions.propose(conn, action, domain, reason)),
]

BY_NAME = {t.name: t for t in TOOLS}

_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool,
          "object": dict, "array": list}


def validate(tool: Tool, args: Any) -> str | None:
    """Minimal JSON-schema check; returns an error message or None."""
    if not isinstance(args, dict):
        return "input must be an object"
    props = tool.input_schema["properties"]
    for key in tool.input_schema.get("required", []):
        if key not in args:
            return f"missing required field {key!r}"
    for key, value in args.items():
        spec = props.get(key)
        if spec is None:
            return f"unknown field {key!r}"
        expected = _TYPES[spec["type"]]
        if isinstance(value, bool) and spec["type"] in ("number", "integer"):
            return f"{key!r} must be {spec['type']}"
        if not isinstance(value, expected):
            return f"{key!r} must be {spec['type']}"
        if "enum" in spec and value not in spec["enum"]:
            return f"{key!r} must be one of {spec['enum']}"
    return None


def execute(conn: sqlite3.Connection, name: str, args: Any) -> tuple[str, bool]:
    """Run a tool; returns (json_text, is_error)."""
    tool = BY_NAME.get(name)
    if tool is None:
        return f"unknown tool {name!r}", True
    if err := validate(tool, args):
        return f"invalid input: {err}", True
    try:
        return json.dumps(tool.handler(conn, **args), default=str), False
    except ValueError as e:
        return str(e), True
