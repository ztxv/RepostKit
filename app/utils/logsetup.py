"""Logging setup with credential redaction on every handler."""

from __future__ import annotations

import logging
import logging.handlers
from collections.abc import Iterable
from pathlib import Path

from app.utils.redact import redact

LOG_FILE_NAME = "repostkit.log"


class RedactingFormatter(logging.Formatter):
    def __init__(self, fmt: str, secrets: Iterable[str] = ()) -> None:
        super().__init__(fmt, datefmt="%Y-%m-%d %H:%M:%S")
        self._secrets = list(secrets)

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record), self._secrets)


def setup_logging(level: str, log_dir: Path | None, secrets: Iterable[str] = ()) -> None:
    fmt = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    formatter = RedactingFormatter(fmt, secrets)
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.setLevel(level)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / LOG_FILE_NAME, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    # Third-party loggers are chatty at INFO.
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def tail_log(log_dir: Path, lines: int = 200) -> list[str]:
    path = log_dir / LOG_FILE_NAME
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        content = fh.readlines()
    return [line.rstrip("\n") for line in content[-lines:]]
