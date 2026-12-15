"""Messages never point people at Claude Code's own sign-in, which for most is a
Claude plan sign-in: the README asks third-party use to go through an API key."""

import re

import pytest

from spelunking import check, policy, sdk_brain

SIGN_IN_HINT = re.compile(r"sign in (there|to Claude Code)|then sign in", re.IGNORECASE)


def test_the_not_signed_in_check_line_names_only_the_api_key():
    p = policy.OpenPolicy(auth_check=lambda path: {"loggedIn": False})
    lines = p.check({}, "/usr/local/bin/claude")
    text = " ".join(line.detail for line in lines if not line.ok)
    assert "ANTHROPIC_API_KEY" in text and not SIGN_IN_HINT.search(text)


def test_the_session_error_for_a_missing_sign_in_names_only_the_api_key():
    text = sdk_brain._ASSISTANT_ERRORS["authentication_failed"]
    assert "ANTHROPIC_API_KEY" in text and not SIGN_IN_HINT.search(text)


def test_the_missing_claude_code_check_line_does_not_send_people_to_sign_in(monkeypatch):
    monkeypatch.setattr(check, "find_claude", lambda configured: None)
    from spelunking.config import Config
    results = check.run_checks(Config(), platform="linux", policy=policy.OpenPolicy(auth_check=lambda p: None), environ={})
    line = next(r for r in results if r.name == "Claude Code")
    assert not line.ok and not SIGN_IN_HINT.search(line.detail)
