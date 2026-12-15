"""Thin async client for the AdGuard Home HTTP API."""
import logging

import httpx

log = logging.getLogger(__name__)


class AdGuard:
    def __init__(self, base_url: str, user: str, password: str):
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), auth=(user, password), timeout=15
        )
        self._user, self._password = user, password

    async def close(self) -> None:
        await self._client.aclose()

    async def ensure_installed(self, install_url: str) -> bool:
        """Complete AdGuard's first-run wizard via its API so the user never sees it.

        Returns True if we just installed it, False if it was already set up.
        """
        async with httpx.AsyncClient(base_url=install_url.rstrip("/"), timeout=10) as c:
            try:
                r = await c.get("/control/install/get_addresses")
            except httpx.HTTPError:
                return False  # wizard isn't listening -> already configured
            if r.status_code != 200:
                return False
            body = {
                "web": {"ip": "0.0.0.0", "port": 80},
                "dns": {"ip": "0.0.0.0", "port": 53},
                "username": self._user,
                "password": self._password,
            }
            r = await c.post("/control/install/configure", json=body)
            r.raise_for_status()
            log.info("AdGuard Home first-run setup completed")
            return True

    async def _get(self, path: str, **params):
        r = await self._client.get(path, params={k: v for k, v in params.items() if v is not None})
        r.raise_for_status()
        return r.json()

    async def _post(self, path: str, body: dict) -> None:
        r = await self._client.post(path, json=body)
        r.raise_for_status()

    async def status(self) -> dict:
        return await self._get("/control/status")

    async def querylog(self, older_than: str | None = None, limit: int = 500) -> dict:
        return await self._get("/control/querylog", older_than=older_than, limit=limit)

    async def clients(self) -> dict:
        return await self._get("/control/clients")

    async def user_rules(self) -> list[str]:
        data = await self._get("/control/filtering/status")
        return list(data.get("user_rules") or [])

    async def set_user_rules(self, rules: list[str]) -> None:
        await self._post("/control/filtering/set_rules", {"rules": rules})
