"""The log file, ~/.spelunking/spelunking.log.

It records what Spelunking did (tool calls, errors, session starts) so a problem
can be traced. It never holds typed text, screenshots or audio, and writing to
it never raises.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

from .config import home

MAX_BYTES = 1_000_000


def open_log(path: Path | None = None, max_bytes: int = MAX_BYTES) -> Callable[[str], None]:
    """Return a function that appends one timestamped line per call."""
    path = Path(path) if path else home() / "spelunking.log"
    lock = threading.Lock()

    def log(line: str) -> None:
        text = " ".join(str(line).split())
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists() and path.stat().st_size >= max_bytes:
                    path.replace(path.with_name(path.name + ".1"))
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(f"{stamp} {text}\n")
            except OSError:
                pass

    return log
