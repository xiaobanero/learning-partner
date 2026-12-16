import os
from pathlib import Path
from urllib.parse import urlsplit

APP_DIR = Path(__file__).resolve().parents[1]


def access_mode() -> str:
    mode = os.environ.get("ACCESS_MODE", "local")
    if mode not in {"local", "public"}:
        raise ValueError("ACCESS_MODE must be local or public")
    return mode


def data_directory() -> Path:
    access_mode()
    configured = os.environ.get("APP_DATA_DIR")
    return Path(configured).resolve() if configured else APP_DIR.parents[1] / "data"


def public_base_url() -> str:
    raw = os.environ.get("PUBLIC_BASE_URL", "").strip()
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("PUBLIC_BASE_URL must be an https URL")
    return raw.rstrip("/")
