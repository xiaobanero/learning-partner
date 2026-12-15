import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]


def data_directory() -> Path:
    if os.environ.get("ACCESS_MODE", "local") != "local":
        raise ValueError("ACCESS_MODE must be local")
    configured = os.environ.get("APP_DATA_DIR")
    return Path(configured).resolve() if configured else APP_DIR.parents[1] / "data"
