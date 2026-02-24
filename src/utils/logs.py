from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Optional


def _resolve_level(level: Optional[int]) -> int:
    if level is not None:
        return level
    env_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    return getattr(logging, env_level, logging.INFO)


def setup_logger(
    name: str = "m5_forecast",
    *,
    log_file: Optional[Path] = None,
    level: Optional[int] = None,
) -> logging.Logger:
    """Create or return a configured logger (idempotent).

    - Avoids duplicated handlers across repeated imports.
    - Honors LOG_LEVEL env var if level is not provided.
    - Logs to stdout and optionally to a file.
    """

    logger = logging.getLogger(name)
    logger.setLevel(_resolve_level(level))
    logger.propagate = False

    if getattr(logger, "_m5_configured", False):
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    setattr(logger, "_m5_configured", True)
    return logger


logger = setup_logger()
