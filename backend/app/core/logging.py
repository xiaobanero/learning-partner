import json
import logging
import os
from datetime import UTC, datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from app.db.connection import MIGRATIONS


def start_log(data: Path) -> logging.Logger:
    folder = data / "logs"
    folder.mkdir(exist_ok=True)
    output = TimedRotatingFileHandler(
        folder / "app.log", when="midnight", backupCount=7, utc=True, encoding="utf8"
    )
    logger = logging.getLogger(f"study-buddy.{data}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(output)
    # Log only allowlisted startup metadata. Never record request URLs, keys or headers.
    logger.info(
        json.dumps(
            {
                "time": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "event": "started",
                "data_dir": str(data),
                "schema": len(MIGRATIONS),
                "mode": os.environ.get("ACCESS_MODE", "local"),
            },
            ensure_ascii=False,
        )
    )
    return logger
