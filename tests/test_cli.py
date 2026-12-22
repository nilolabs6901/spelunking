import sys
import types

import pytest

from spelunking import cli
from spelunking.check import CheckResult
from spelunking.config import Config
from spelunking.policy import OpenPolicy


def test_version_flag_prints_version(capsys):
    assert cli.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "spelunking 0.3.0"


def test_check_flag_prints_the_report_and_fails_on_a_problem(monkeypatch, capsys):
    monkeypatch.setattr(cli.check, "run_checks", lambda config, policy=None: [CheckResult("Claude Code", False, "not found")])
    assert cli.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "Claude Code" in out


def test_check_flag_passes_when_all_is_well(monkeypatch, capsys):
    monkeypatch.setattr(cli.check, "run_checks", lambda config, policy=None: [CheckResult("Claude Code", True, "found")])
    assert cli.main(["--check"]) == 0


def test_plain_run_and_demo_start_the_app(monkeypatch):
    started = []
    monkeypatch.setattr(cli, "run_app", lambda config, demo, policy=None: started.append(demo) or 0)
    assert cli.main([]) == 0 and cli.main(["--demo"]) == 0
    assert started == [False, True]


def test_once_runs_one_instruction_without_the_interface(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "run_once", lambda config, text, policy=None: seen.append(text) or 0)
    assert cli.main(["--once", "open Safari"]) == 0
    assert seen == ["open Safari"]


def test_once_needs_some_text(monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_once", lambda config, text, policy=None: 0)
    assert cli.main(["--once", "   "]) == 2
    assert "instruction" in capsys.readouterr().err


def test_selftest_flag(monkeypatch):
    ran = []
    monkeypatch.setattr(cli, "run_selftest", lambda config: ran.append(True) or 0)
    assert cli.main(["--selftest"]) == 0 and ran == [True]


def test_listen_test_flag_runs_the_listen_test_and_builds_no_app(monkeypatch):
    import spelunking.voice.listen_test as listen_test

    seen = []
    monkeypatch.setattr(listen_test, "main", lambda config: seen.append(config) or 7)
    monkeypatch.setattr(cli, "run_app", lambda *args, **kwargs: pytest.fail("the app was built"))
    monkeypatch.setattr(cli, "run_once", lambda *args, **kwargs: pytest.fail("a session was started"))
    assert cli.main(["--listen-test"]) == 7
    assert len(seen) == 1 and isinstance(seen[0], Config)


def test_the_help_says_the_listen_test_starts_nothing_and_writes_nothing(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "--listen-test" in help_text
    assert "listen and print what would be taken; starts no Claude session and writes nothing" in help_text


def test_modes_cannot_be_combined():
    with pytest.raises(SystemExit) as err:
        cli.main(["--demo", "--check"])
    assert err.value.code == 2


def test_module_entry_point_exists():
    import spelunking.__main__  # noqa: F401


def test_main_hands_its_policy_to_the_check_the_app_and_the_one_shot_run(monkeypatch):
    seen = {}
    monkeypatch.setattr(cli.check, "run_checks",
                        lambda config, policy=None: seen.setdefault("check", policy) and [])
    monkeypatch.setattr(cli, "run_app",
                        lambda config, demo, policy=None: seen.setdefault("app", policy) and 0)
    monkeypatch.setattr(cli, "run_once",
                        lambda config, text, policy=None: seen.setdefault("once", policy) and 0)
    marker = object()
    cli.main(["--check"], policy=marker)
    cli.main([], policy=marker)
    cli.main(["--once", "open Safari"], policy=marker)
    assert seen == {"check": marker, "app": marker, "once": marker}


def test_without_a_policy_of_its_own_the_command_chooses_the_open_one(monkeypatch):
    seen = []
    monkeypatch.setattr(cli.check, "run_checks", lambda config, policy=None: seen.append(policy) or [])
    monkeypatch.setattr(cli, "run_app", lambda config, demo, policy=None: seen.append(policy) or 0)
    monkeypatch.setattr(cli, "run_once", lambda config, text, policy=None: seen.append(policy) or 0)
    cli.main(["--check"])
    cli.main([])
    cli.main(["--once", "open Safari"])
    assert len(seen) == 3 and all(isinstance(policy, OpenPolicy) for policy in seen)


def test_the_app_is_built_with_the_policy(monkeypatch):
    seen = {}

    class App:
        def __init__(self, config, demo=False, policy=None):
            seen.update(demo=demo, policy=policy)

        def run(self):
            return 7

    # A stand-in module, so this runs without Qt.
    monkeypatch.setitem(sys.modules, "spelunking.app", types.SimpleNamespace(SpelunkingApp=App))
    marker = object()
    assert cli.run_app(Config(), True, marker) == 7
    assert seen == {"demo": True, "policy": marker}


def test_the_one_shot_run_is_started_with_the_policy(monkeypatch):
    seen = {}

    def headless_main(config, text, policy):
        seen.update(text=text, policy=policy)
        return 5

    monkeypatch.setitem(sys.modules, "spelunking.headless", types.SimpleNamespace(main=headless_main))
    marker = object()
    assert cli.run_once(Config(), "open Safari", marker) == 5
    assert seen == {"text": "open Safari", "policy": marker}


def test_the_app_and_the_one_shot_run_cannot_be_started_without_a_policy(monkeypatch):
    # Stand-ins, so that nothing real starts even if a policy stops being required.
    class App:
        def __init__(self, *args, **kwargs):
            pass

        def run(self):
            return 0

    monkeypatch.setitem(sys.modules, "spelunking.app", types.SimpleNamespace(SpelunkingApp=App))
    monkeypatch.setitem(sys.modules, "spelunking.headless", types.SimpleNamespace(main=lambda *a, **k: 0))
    with pytest.raises(TypeError):
        cli.run_app(Config(), False)
    with pytest.raises(TypeError):
        cli.run_once(Config(), "open Safari")
