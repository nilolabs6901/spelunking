"""Finding Claude Code on this machine and reading its sign-in state."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

_COMMON_CLAUDE_PATHS = ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def find_claude(configured: str) -> str | None:
    """Locate the installed Claude Code binary. None when there is none: the
    copy that comes inside the Agent SDK is never used in its place."""
    if configured and configured != "auto":
        path = Path(configured).expanduser()
        return str(path) if path.is_file() else None
    found = shutil.which("claude")
    if found:
        return found
    for candidate in _COMMON_CLAUDE_PATHS:
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path)
    return None


def auth_status(cli_path: str | None) -> dict | None:
    """`claude auth status` as a dict, or None when it cannot be read."""
    try:
        proc = subprocess.run(
            [cli_path or "claude", "auth", "status"], capture_output=True, text=True, timeout=15
        )
        out = proc.stdout or ""
        # The JSON may have a notice printed before or after it.
        data = json.loads(out[out.index("{"): out.rindex("}") + 1])
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
