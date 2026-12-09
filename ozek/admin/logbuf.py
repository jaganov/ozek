"""In-memory ring buffer of server log lines (polled by the web UI)."""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from typing import Any, Optional


class LogBuffer:
    def __init__(self, maxlen: int = 2000) -> None:
        self._lines: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._mu = threading.Lock()
        self._seq = 0

    def add(self, msg: str, *, level: str = "info", source: str = "server") -> int:
        with self._mu:
            self._seq += 1
            self._lines.append(
                {
                    "id": self._seq,
                    "ts": time.time(),
                    "level": level,
                    "source": source,
                    "msg": msg.rstrip("\n"),
                }
            )
            return self._seq

    def since(self, after: int = 0, *, limit: int = 500, source: Optional[str] = None) -> list[dict[str, Any]]:
        with self._mu:
            items = [x for x in self._lines if x["id"] > after]
        if source:
            items = [x for x in items if x["source"] == source]
        return items[-limit:]

    def clear(self) -> None:
        with self._mu:
            self._lines.clear()


logs = LogBuffer()


def log(msg: str, *, level: str = "info", source: str = "server", echo: bool = True) -> None:
    logs.add(msg, level=level, source=source)
    if echo:
        sys.stderr.write(msg.rstrip("\n") + "\n")
