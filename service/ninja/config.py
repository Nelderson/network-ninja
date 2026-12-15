import os
from dataclasses import dataclass
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    adguard_url: str = os.environ.get("ADGUARD_URL", "http://localhost:3000")
    adguard_install_url: str = os.environ.get("ADGUARD_INSTALL_URL", "http://localhost:3000")
    adguard_user: str = os.environ.get("ADGUARD_USER", "admin")
    adguard_password: str = os.environ.get("ADGUARD_PASSWORD", "")
    lan_ip: str = os.environ.get("LAN_IP", "")
    gateway_ip: str = os.environ.get("GATEWAY_IP", "")
    data_dir: Path = Path(os.environ.get("DATA_DIR", "./data"))
    ai_provider: str = os.environ.get("AI_PROVIDER", "none").strip().lower() or "none"
    ai_model: str = os.environ.get("AI_MODEL", "claude-opus-5-5")
    retention_hours: int = _int("RETENTION_HOURS", 72)
    patrol_interval_hours: int = _int("PATROL_INTERVAL_HOURS", 6)
    ingest_interval_seconds: int = _int("INGEST_INTERVAL_SECONDS", 30)
    probe_interval_seconds: int = _int("PROBE_INTERVAL_SECONDS", 60)

    @property
    def ai_enabled(self) -> bool:
        """Built-in AI is optional; by default people bring their own agent CLI (`./ninja agent`)."""
        if self.ai_provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
            return False  # e.g. an older .env with AI_PROVIDER=anthropic but no key
        return self.ai_provider != "none"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ninja.db"


settings = Settings()
