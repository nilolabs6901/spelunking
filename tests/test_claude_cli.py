from spelunking import claude_cli
from spelunking.claude_cli import auth_status, find_claude


def test_auth_status_reads_the_json_even_with_other_lines_around_it(monkeypatch):
    class Done:
        stdout = 'A new version is available.\n{\n  "loggedIn": true,\n  "apiProvider": "firstParty"\n}\nBye\n'

    monkeypatch.setattr(claude_cli.subprocess, "run", lambda *args, **kwargs: Done())
    assert auth_status("claude") == {"loggedIn": True, "apiProvider": "firstParty"}
    Done.stdout = "not signed in"
    assert auth_status("claude") is None


def test_find_claude_prefers_configured_path_then_path_lookup(tmp_path, monkeypatch):
    exe = tmp_path / "claude"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert find_claude(str(exe)) == str(exe)
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "/opt/bin/claude")
    assert find_claude("auto") == "/opt/bin/claude"
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_cli, "_COMMON_CLAUDE_PATHS", ())
    assert find_claude("auto") is None
    assert find_claude(str(tmp_path / "missing")) is None
