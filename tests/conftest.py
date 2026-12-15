import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Keep every test away from the real ~/.spelunking."""
    monkeypatch.setenv("SPELUNKING_HOME", str(tmp_path / "spelunking-home"))


@pytest.fixture(autouse=True)
def _claude_code_is_installed(monkeypatch):
    """The app starts no session unless it finds an installed Claude Code. In
    tests the session is a stand-in, so the lookup is one too."""
    monkeypatch.setattr("spelunking.claude_cli.find_claude", lambda configured: "/usr/local/bin/claude")
