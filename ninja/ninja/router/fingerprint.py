"""Identify the router at the gateway address from what its web UI serves."""
import re
from dataclasses import dataclass

import httpx

from .catalog import GENERIC, ROUTERS, Router

_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_MODEL = re.compile(r'"longName"\s*:\s*"([^"]{2,60})"')  # UniFi OS manifest


@dataclass
class Evidence:
    reachable: bool
    title: str = ""
    final_url: str = ""
    server: str = ""
    realm: str = ""
    body: str = ""

    def haystacks(self) -> tuple[str, str]:
        strong = " ".join([self.title, self.server, self.realm, self.final_url]).lower()
        return strong, self.body.lower()


def collect(gateway: str, timeout: float = 4.0) -> Evidence:
    ev = Evidence(reachable=False)
    with httpx.Client(timeout=timeout, follow_redirects=True, verify=False) as client:
        for scheme in ("http", "https"):
            try:
                r = client.get(f"{scheme}://{gateway}/")
            except httpx.HTTPError:
                continue
            ev.reachable = True
            body = r.text[:100_000]
            m = _TITLE.search(body)
            ev.title = ev.title or (re.sub(r"\s+", " ", m.group(1)).strip() if m else "")
            ev.final_url = ev.final_url or str(r.url)
            ev.server = ev.server or r.headers.get("server", "")
            ev.realm = ev.realm or r.headers.get("www-authenticate", "")
            ev.body += " " + body
    return ev


def _matches(keyword: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text) is not None


def identify(ev: Evidence) -> tuple[Router, int, list[str]]:
    """Return (router, score, matched_keywords). Strong fields count triple."""
    strong, body = ev.haystacks()
    best, best_score, best_hits = GENERIC, 0, []
    for router in ROUTERS:
        score, hits = 0, []
        for kw in router.keywords:
            if _matches(kw, strong):
                score, hits = score + 3, hits + [kw]
            elif _matches(kw, body):
                score, hits = score + 1, hits + [kw]
        if score > best_score:
            best, best_score, best_hits = router, score, hits
    return best, best_score, best_hits


SUPPORT_SUMMARY = {
    "lan_dns": "Supported: set the DNS your router gives to devices.",
    "wan_dns": "Partly supported: filtering works, but all queries will appear to come from the router.",
    "app": "Supported through the vendor's app.",
    "locked": "Your ISP locks this setting, but there are workarounds.",
}


def render(router: Router, ip: str, gateway: str) -> list[str]:
    fill = lambda s: s.format(ip=ip or "<this machine's IP>", gateway=gateway or "<router IP>")  # noqa: E731
    lines = [f"Router: {router.name}", f"Admin:  {fill(router.admin_hint)}",
             SUPPORT_SUMMARY[router.support], ""]
    lines += [f"  {i}. {fill(s)}" for i, s in enumerate(router.steps, 1)]
    if router.notes:
        lines.append("")
        lines += [f"  - {fill(n)}" for n in router.notes]
    return lines


def detect(gateway: str, ip: str) -> dict:
    if not gateway:
        router, score, hits, ev = GENERIC, 0, [], Evidence(reachable=False)
    else:
        ev = collect(gateway)
        router, score, hits = identify(ev) if ev.reachable else (GENERIC, 0, [])
    confidence = "high" if score >= 3 else "low" if score else "none"
    model = _MODEL.search(ev.body)
    instructions = render(router, ip, gateway)
    if model:
        instructions[0] += f" ({model.group(1)})"
    return {
        "gateway": gateway,
        "reachable": ev.reachable,
        "page_title": ev.title,
        "router_id": router.id,
        "router": router.name,
        "confidence": confidence,
        "matched": hits,
        "support": router.support,
        "model": model.group(1) if model else None,
        "instructions": instructions,
    }
