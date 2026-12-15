import pytest

from fakes import FakePolicy
from spelunking import check
from spelunking.check import CheckResult, exit_code, format_report, run_checks
from spelunking.config import Config
from spelunking.policy import CheckLine, OpenPolicy

PLAN = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}


def by_name(results):
    return {r.name: r for r in results}


def checks(monkeypatch, claude="/usr/local/bin/claude", auth=PLAN, platform="linux", environ=None):
    monkeypatch.setattr(check, "find_claude", lambda configured: claude)
    policy = OpenPolicy(auth_check=lambda path: auth)
    return by_name(run_checks(Config(), platform=platform, policy=policy, environ=environ or {}))


def test_check_reports_missing_claude(monkeypatch):
    results = checks(monkeypatch, claude=None)
    assert results["Claude Code"].ok is False and "install" in results["Claude Code"].detail.lower()
    assert results["Sign-in"].ok is False


def test_check_reports_where_claude_code_is(monkeypatch):
    results = checks(monkeypatch)
    assert results["Claude Code"].ok and "/usr/local/bin/claude" in results["Claude Code"].detail


def test_check_reports_an_api_key_without_showing_it(monkeypatch):
    result = checks(monkeypatch, environ={"ANTHROPIC_API_KEY": "sk-test-value"})["Sign-in"]
    assert result.ok and not result.warn and "sk-test-value" not in result.detail


def test_check_notes_a_plan_sign_in_and_fails_when_nothing_is_signed_in(monkeypatch):
    assert checks(monkeypatch)["Sign-in"].warn
    assert checks(monkeypatch, auth={"loggedIn": False})["Sign-in"].ok is False


def test_check_shows_the_lines_of_the_policy_it_is_given(monkeypatch):
    policy = FakePolicy()
    policy.lines = [CheckLine("Custom", True, "From the policy.", True)]
    monkeypatch.setattr(check, "find_claude", lambda configured: "/x/claude")
    result = by_name(run_checks(Config(), platform="linux", policy=policy, environ={}))["Custom"]
    assert result.ok and result.warn and result.detail == "From the policy."


def test_check_says_spelunking_needs_a_mac_elsewhere(monkeypatch):
    results = checks(monkeypatch, platform="linux")
    assert results["macOS"].ok is False
    assert "Accessibility" not in results and "Screen Recording" not in results


def test_check_reports_the_speech_model(monkeypatch, tmp_path):
    model = tmp_path / "ggml-base.en.bin"
    model.write_bytes(b"x")
    monkeypatch.setattr(check, "find_model", lambda configured: model)
    assert str(model) in checks(monkeypatch)["Speech model"].detail
    monkeypatch.setattr(check, "find_model", lambda configured: None)
    missing = checks(monkeypatch)["Speech model"]
    assert missing.ok and missing.warn and "voice" in missing.detail.lower()


def test_format_report_marks_pass_warn_and_fail():
    text = format_report([
        CheckResult("Claude Code", True, "found"),
        CheckResult("Sign-in", False, "not signed in"),
        CheckResult("Speech model", True, "none found", warn=True),
    ])
    lines = text.splitlines()
    assert lines[0].startswith("ok") and "Claude Code" in lines[0] and "found" in lines[0]
    assert lines[1].startswith("FAIL") and "Sign-in" in lines[1]
    assert lines[2].startswith("note") and "Speech model" in lines[2]
    assert "1 problem" in lines[-1]
    assert "\u2014" not in text


def test_format_report_says_when_everything_passes():
    assert "ready" in format_report([CheckResult("Claude Code", True, "found")]).splitlines()[-1]


def test_exit_code_fails_only_on_real_problems():
    assert exit_code([CheckResult("a", True, ""), CheckResult("b", True, "", warn=True)]) == 0
    assert exit_code([CheckResult("a", True, ""), CheckResult("b", False, "")]) == 1


def test_permissions_message_names_what_is_missing():
    from spelunking.messages import permissions_message

    assert permissions_message([]) == ""
    one = permissions_message(["Accessibility"])
    assert "needs Accessibility." in one and "Turn it on" in one
    three = permissions_message(["Accessibility", "Screen Recording", "Input Monitoring"])
    assert "Accessibility, Screen Recording and Input Monitoring" in three and "Turn them on" in three
    assert "Privacy & Security" in three and "\u2014" not in three


def test_the_checks_cannot_run_without_a_policy(monkeypatch):
    monkeypatch.setattr(check, "find_claude", lambda configured: "/usr/local/bin/claude")
    monkeypatch.setattr("spelunking.policy.auth_status", lambda cli: None)  # never the real Claude Code
    with pytest.raises(TypeError):
        run_checks(Config(), platform="linux", environ={})
    with pytest.raises(TypeError, match="sign-in policy"):
        run_checks(Config(), platform="linux", policy=None, environ={})
