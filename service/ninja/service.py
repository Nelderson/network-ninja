"""Long-running service: first-run setup, ingest/probe/patrol loops, and the web UI."""
import asyncio
import json
import logging
import time

import uvicorn

from . import agent, db, ingest, probes, router
from .adguard import AdGuard
from .config import settings
from .providers import ProviderError

log = logging.getLogger("ninja")


async def _wait_for_adguard(ag: AdGuard) -> None:
    for attempt in range(90):
        try:
            if await ag.ensure_installed(settings.adguard_install_url):
                await asyncio.sleep(3)  # AdGuard restarts its web server after setup
            await ag.status()
            return
        except Exception as e:  # noqa: BLE001 - keep retrying until AdGuard is up
            if attempt % 10 == 0:
                log.info("waiting for AdGuard Home (%s)", type(e).__name__)
            await asyncio.sleep(2)
    raise RuntimeError("AdGuard Home never became reachable; check `docker compose logs adguard`.")


async def _every(seconds: float, name: str, fn) -> None:
    while True:
        try:
            await fn()
        except Exception:  # noqa: BLE001 - a failed tick must not kill the loop
            log.exception("%s failed", name)
        await asyncio.sleep(seconds)


async def _patrol_loop() -> None:
    interval = settings.patrol_interval_hours * 3600
    if interval <= 0:
        return
    while True:
        with db.session() as conn:
            last = float(db.get_meta(conn, "last_patrol_ts") or 0)
            if not last:  # don't patrol an empty database; wait one interval first
                db.set_meta(conn, "last_patrol_ts", str(time.time()))
                last = time.time()
        wait = last + interval - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
            continue
        with db.session() as conn:
            db.set_meta(conn, "last_patrol_ts", str(time.time()))
        try:
            log.info("running patrol")
            await asyncio.to_thread(agent.patrol)
        except ProviderError as e:
            log.warning("patrol skipped: %s", e)
        except Exception:  # noqa: BLE001
            log.exception("patrol failed")


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db.init()
    ag = AdGuard(settings.adguard_url, settings.adguard_user, settings.adguard_password)
    await _wait_for_adguard(ag)

    detected = await asyncio.to_thread(router.detect, settings.gateway_ip, settings.lan_ip)
    with db.session() as conn:
        db.set_meta(conn, "router", json.dumps(detected))
        db.set_meta(conn, "ready_ts", str(time.time()))
    log.info("ready; router looks like: %s (%s confidence)", detected["router"], detected["confidence"])

    ingest_conn, probe_conn = db.connect(), db.connect()

    async def do_ingest():
        n = await ingest.ingest_once(ag, ingest_conn, settings.retention_hours)
        if n:
            log.debug("ingested %d queries", n)

    async def do_probe():
        await probes.probe_once(probe_conn)

    from .web import create_app
    server = uvicorn.Server(uvicorn.Config(create_app(ag), host="0.0.0.0", port=8080, log_level="warning"))
    await asyncio.gather(
        _every(settings.ingest_interval_seconds, "ingest", do_ingest),
        _every(settings.probe_interval_seconds, "probe", do_probe),
        _patrol_loop(),
        server.serve(),
    )
