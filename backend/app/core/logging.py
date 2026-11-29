import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("data_intelligence")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)


def event(name: str, **fields: Any) -> None:
    logging.getLogger("data_intelligence").info(
        json.dumps({"timestamp": datetime.now(UTC).isoformat(), "event": name, **fields})
    )
