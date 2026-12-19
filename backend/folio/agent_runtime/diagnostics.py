"""Opt-in, content-free local diagnostics for Agent execution."""

import json
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


_LOGGER_NAME = "folio.execution_diagnostics"
_HANDLER_PATHS: set[str] = set()


def emit_execution_diagnostic(record: dict) -> None:
    """Write safe structured events only when a local diagnostic path is configured.

    No message, prompt, tool arguments, retrieved body, or credential is accepted
    by this helper. Callers pass an explicit allowlisted record.
    """
    configured_path = os.getenv("FOLIO_AGENT_DIAGNOSTICS_PATH")
    if not configured_path:
        return
    path = str(Path(configured_path).resolve())
    logger = logging.getLogger(_LOGGER_NAME)
    if path not in _HANDLER_PATHS:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=512 * 1024, backupCount=1, encoding="utf-8")
        except OSError:
            # Diagnostics must not change a Run's business result if local disk is unavailable.
            return
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        _HANDLER_PATHS.add(path)
    logger.info(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
