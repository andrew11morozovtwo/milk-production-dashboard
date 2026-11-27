from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any


class AuditLogger:
    """Журнал административных операций без секретов и заголовков."""

    _SENSITIVE_KEYS = (
        "password",
        "token",
        "authorization",
        "header",
        "secret",
        "href",
        "url",
    )

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.logger = logging.getLogger(f"milk_dashboard.audit.{id(self)}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = True
        handler = logging.FileHandler(self.path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        self.logger.addHandler(handler)

    def event(self, event: str, **fields: Any) -> None:
        safe_fields = []
        for key, value in fields.items():
            lower_key = key.lower()
            if any(marker in lower_key for marker in self._SENSITIVE_KEYS):
                continue
            text = self._sanitize(str(value))
            safe_fields.append(f"{key}={text}")
        suffix = " " + " ".join(safe_fields) if safe_fields else ""
        self.logger.info("%s%s", event, suffix)

    @staticmethod
    def _sanitize(value: str) -> str:
        value = re.sub(r"OAuth\s+\S+", "OAuth [REDACTED]", value, flags=re.I)
        value = re.sub(r"https?://\S+", "[URL REDACTED]", value, flags=re.I)
        return value.replace("\n", " ").replace("\r", " ")[:1000]
