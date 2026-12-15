"""Active health checks, so the agent can tell 'AdGuard is slow' from 'the ISP is down'."""
import asyncio
import socket
import sqlite3
import time
from urllib.parse import urlparse

import dns.resolver

from .config import settings

TEST_DOMAIN = "example.com"


def _dns_probe(server: str) -> tuple[bool, float | None, str]:
    r = dns.resolver.Resolver(configure=False)
    r.nameservers = [server]
    r.lifetime = 3
    start = time.perf_counter()
    try:
        r.resolve(TEST_DOMAIN, "A")
        return True, (time.perf_counter() - start) * 1000, ""
    except Exception as e:  # noqa: BLE001 - any failure is a failed probe
        return False, None, type(e).__name__


def _tcp_probe(host: str, port: int) -> tuple[bool, float | None, str]:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=3):
            return True, (time.perf_counter() - start) * 1000, ""
    except OSError as e:
        return False, None, type(e).__name__


def _targets() -> list[tuple[str, str, callable]]:
    adguard_host = urlparse(settings.adguard_url).hostname or "127.0.0.1"
    try:
        adguard_ip = socket.gethostbyname(adguard_host)
    except OSError:
        adguard_ip = adguard_host
    targets = [
        ("dns", f"adguard ({adguard_ip})", lambda: _dns_probe(adguard_ip)),
        ("dns", "cloudflare 1.1.1.1", lambda: _dns_probe("1.1.1.1")),
        ("tcp", "internet 1.1.1.1:443", lambda: _tcp_probe("1.1.1.1", 443)),
    ]
    if settings.gateway_ip:
        targets.append(("tcp", f"router {settings.gateway_ip}:80",
                        lambda: _tcp_probe(settings.gateway_ip, 80)))
    return targets


async def probe_once(conn: sqlite3.Connection) -> None:
    now = time.time()
    targets = _targets()
    results = await asyncio.gather(*(asyncio.to_thread(fn) for _, _, fn in targets))
    conn.executemany(
        "INSERT INTO probes (ts, kind, target, ok, latency_ms, detail) VALUES (?, ?, ?, ?, ?, ?)",
        [(now, kind, name, int(ok), ms, detail)
         for (kind, name, _), (ok, ms, detail) in zip(targets, results)],
    )
    conn.commit()
