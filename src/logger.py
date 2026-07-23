"""Application and per-request logging."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from threading import RLock
from typing import Any

from src.config import Config
from src.utils import json_safe


SHANGHAI_TZ = timezone(timedelta(hours=8))
_LOCK = RLock()
_CONFIGURED = False
logger = logging.getLogger(__name__)


class ShanghaiFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        value = datetime.fromtimestamp(record.created, tz=SHANGHAI_TZ)
        if datefmt:
            return value.strftime(datefmt)
        return value.strftime("%Y-%m-%d %H:%M:%S") + f".{int(record.msecs):03d}"


def setup_logging(
    log_filename: str = "semantic_graph_query.log",
    console: bool = True,
) -> None:
    global _CONFIGURED
    with _LOCK:
        if _CONFIGURED:
            return
        log_dir = Path(Config.LOG_DIR)
        log_dir.mkdir(parents=True, exist_ok=True)
        formatter = ShanghaiFormatter(
            "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
        )
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        file_handler = TimedRotatingFileHandler(
            filename=log_dir / log_filename,
            when="midnight",
            backupCount=Config.LOG_BACKUP_DAYS,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
        if console:
            console_handler = logging.StreamHandler()
            console_handler.setFormatter(formatter)
            root.addHandler(console_handler)
        _CONFIGURED = True


class SearchResultLogger:
    """Write one complete JSON audit file for every planning/search request."""

    def __init__(self, log_dir: str | None = None) -> None:
        base_dir = Path(Config.LOG_DIR)
        self.log_dir = Path(log_dir) if log_dir else base_dir / "graph_search"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def log(self, payload: dict[str, Any]) -> Path | None:
        try:
            now = datetime.now(tz=SHANGHAI_TZ)
            daily_dir = self.log_dir / now.strftime("%Y-%m-%d")
            daily_dir.mkdir(parents=True, exist_ok=True)
            request_id = re.sub(
                r"[^A-Za-z0-9_-]", "_", str(payload.get("request_id", "unknown"))
            )
            filename = f"{now.strftime('%H%M%S_%f')}_{request_id}.json"
            destination = daily_dir / filename
            temporary = destination.with_suffix(".tmp")
            document = {
                "timestamp": now.isoformat(timespec="milliseconds"),
                **json_safe(payload),
            }
            temporary.write_text(
                json.dumps(document, ensure_ascii=False, indent=2, default=str) + "\n",
                encoding="utf-8",
            )
            temporary.replace(destination)
            logger.info("完整语义图检索日志已记录: %s", destination)
            return destination
        except Exception as exc:
            logger.error("记录完整语义图检索日志失败: %s", exc, exc_info=True)
            return None

