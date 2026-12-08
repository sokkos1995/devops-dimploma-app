import os
from dataclasses import dataclass
from pathlib import Path

TOKEN_HEADER = "X-Simulator-Token"


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _is_number(raw: str) -> bool:
    body = raw[1:] if raw.startswith(("+", "-")) else raw
    if body.count(".") > 1 or body in {"", "."}:
        return False
    return body.replace(".", "", 1).isdigit()


def _number(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    text = raw.strip()
    if not _is_number(text):
        return default
    value = float(text)
    if value <= 0:
        return default
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    simulator_enabled: bool
    simulator_token: str
    simulator_interval: float
    app_url: str
    stale_seconds: float = 30
    retention_seconds: float = 24 * 60 * 60

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("SIMULATOR_TOKEN", "diploma-sim").strip() or "diploma-sim"
        app_url = os.environ.get("APP_URL", "http://127.0.0.1:8000").strip() or "http://127.0.0.1:8000"
        data_dir = Path(os.environ.get("DATA_DIR", "data").strip() or "data")
        return cls(
            data_dir=data_dir,
            simulator_enabled=_flag("SIMULATOR_ENABLED", True),
            simulator_token=token,
            simulator_interval=_number("SIMULATOR_INTERVAL", 5),
            app_url=app_url,
        )
