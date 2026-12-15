"""The whole app wired together, with stand-in backends and no display."""

import asyncio
import os
import time
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6.QtWidgets")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

from fakes import FakeBrain, SlowTyper  # noqa: E402
from spelunking.brain import ScriptedBrain  # noqa: E402
from spelunking.config import Config, load  # noqa: E402
from spelunking.control import FakeController  # noqa: E402
from spelunking.geometry import ScreenGeometry  # noqa: E402
from spelunking.screen import FakeScreen  # noqa: E402
from spelunking.usage import TaskUsage  # noqa: E402

GEO = ScreenGeometry.fit(1280, 800, 1280, 800)
Key = QtCore.Qt.Key


async def instant(_seconds):
    await asyncio.sleep(0)


@pytest.fixture(scope="module")
def qt():
    plugins = Path(QtCore.QLibraryInfo.path(QtCore.QLibraryInfo.LibraryPath.PluginsPath)) / "platforms"
    if not any("offscreen" in p.name for p in plugins.glob("*")):
        pytest.skip("the Qt offscreen platform plugin is not installed")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def pump(condition, timeout=5.0):
    """Run the Qt event loop until `condition` holds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


class FakeShell:
    def __init__(self, missing=()):
        self.missing = list(missing)
        self.requested = []
        self.activated = []
        self.self_activations = 0
        self.click_through = []
        self.front = (4242, "Safari")

    def prepare(self):
        pass

    def style(self, bar, overlay):
        return [11, 12]

    def frontmost(self):
        return self.front

    def activate(self, pid):
        self.activated.append(pid)
        return True

    def activate_self(self):
        self.self_activations += 1

    def set_click_through(self, bar, on):
        self.click_through.append(on)

    def missing_permissions(self):
        return list(self.missing)

    def request_permissions(self, names):
        self.requested.append(list(names))


class FakeTap:
    def __init__(self, arbiter, starts=True):
        self.arbiter = arbiter
        self.starts = starts
        self.available = False
        self.stopped = False

    def start(self):
        self.available = self.starts
        return self.starts

    def stop(self):
        self.stopped = True


def make_app(script=None, shell=None, tap_starts=True, live=True, config=None, controller=None):
    from spelunking.app import Backends, SpelunkingApp

    shell = shell or FakeShell()
    taps = []

    def make_brain(cfg, runner, listener, prompt):
        if script is None:
            return FakeBrain(runner, listener, prompt)
        return ScriptedBrain(runner, listener, script)

    def make_tap(arbiter):
        taps.append(FakeTap(arbiter, tap_starts))
        return taps[-1]

    backends = Backends(controller or FakeController(), FakeScreen(GEO), make_brain, shell, make_tap, live=live)
    app = SpelunkingApp(config or Config(settle_scale=0.0), backends=backends, sleep=instant)
    app.setup()
    app.test_shell, app.test_taps = shell, taps
    settle_focus(app)
    return app


def settle_focus(app):
    """The offscreen platform gives a newly shown window the keyboard, which macOS
    does not do for the bar. Put the bar back to how it starts on a Mac."""
    pump(lambda: False, timeout=0.05)
    app.bar.input.clearFocus()
    QtWidgets.QApplication.processEvents()
    assert not app._bar_focused


def submit(app, text):
    app.bar.input.setText(text)
    QtTest.QTest.keyClick(app.bar.input, Key.Key_Return)


def test_demo_tour_runs_end_to_end(qt):
    from spelunking.app import SpelunkingApp

    app = SpelunkingApp(Config(settle_scale=0.0), demo=True, sleep=instant)
    app.setup()
    settle_focus(app)
    try:
        texts = []
        app.bridge.text.connect(texts.append)
        submit(app, "show me")
        assert pump(lambda: not app.bar.confirm_panel.isHidden())
        assert pump(lambda: app.shown_state == "confirm")
        assert app.overlay.annotations and texts and "demo" in texts[0].lower()
        app.bar.approve_button.click()
        assert pump(lambda: app.shown_state == "idle" and not app.manager.busy)
        assert app.bar.confirm_panel.isHidden()
        assert any(call[0] == "click" for call in app.controller.calls)
        assert any(call[0] == "type_text" for call in app.controller.calls)
    finally:
        app.shutdown()


def test_typed_instruction_returns_focus_then_reaches_the_brain(qt):
    app = make_app()
    try:
        app.toggle_bar()  # the hotkey
        assert app.test_shell.self_activations == 1
        QtWidgets.QApplication.sendEvent(app.bar.input, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn))
        submit(app, "open the report")
        assert app.test_shell.activated == [4242]  # back to the app the user was in
        assert pump(lambda: app.manager.session is not None and app.manager.session.brain.sent == ["open the report"])
    finally:
        app.shutdown()


def test_windows_are_left_out_of_screenshots_and_the_tap_is_started(qt):
    app = make_app()
    try:
        assert app.backends.exclude_ids == [11, 12]
        assert app.test_taps and app.test_taps[0].available
    finally:
        app.shutdown()
    assert app.test_taps[0].stopped


def test_bar_focus_pauses_actions(qt):
    app = make_app()
    try:
        app.bar.focus_changed.emit(True)
        submit(app, "one")
        assert pump(lambda: app.manager.session is not None)
        assert app.manager.paused
        app.bar.focus_changed.emit(False)
        assert not app.manager.paused
    finally:
        app.shutdown()


def test_bar_lets_clicks_through_only_while_spelunking_works(qt):
    app = make_app()
    try:
        shell = app.test_shell
        app.bridge.on_state("thinking")
        assert pump(lambda: app.shown_state == "thinking") and shell.click_through == [True]
        app.bridge.on_state("acting")
        assert pump(lambda: app.shown_state == "acting") and shell.click_through == [True]
        app.bar.focus_changed.emit(True)  # the user opens the bar to steer
        assert app.shown_state == "acting" and shell.click_through == [True]  # no session, so nothing to pause
        app.bridge.on_state("idle")
        assert pump(lambda: app.shown_state == "idle") and shell.click_through == [True, False]
    finally:
        app.shutdown()


def test_bar_takes_clicks_while_it_waits_for_an_answer(qt):
    script = {"go": [("confirm", {"summary": "Send it?"})]}
    app = make_app(script)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        assert app.test_shell.click_through[-1:] in ([], [False])
        app.bar.deny_button.click()
        assert pump(lambda: app.shown_state == "idle")
        assert app.test_shell.click_through[-1:] in ([], [False])
    finally:
        app.shutdown()


def test_stop_button_stops_a_task_that_is_waiting(qt):
    script = {"go": [("screenshot", {}), ("confirm", {"summary": "Send it?"}), ("click", {"x": 10, "y": 10})]}
    app = make_app(script)
    try:
        submit(app, "go")
        assert pump(lambda: not app.bar.confirm_panel.isHidden())
        app.bar.stop_button.click()
        assert pump(lambda: app.shown_state == "stopped")
        assert app.bar.confirm_panel.isHidden()
        assert not any(call[0] == "click" for call in app.controller.calls)
    finally:
        app.shutdown()


def test_escape_twice_from_the_tap_stops_the_task(qt):
    from spelunking.arbiter import RawEvent

    script = {"go": [("screenshot", {}), ("confirm", {"summary": "Send it?"}), ("click", {"x": 10, "y": 10})]}
    app = make_app(script)
    try:
        submit(app, "go")
        assert pump(lambda: not app.bar.confirm_panel.isHidden())
        arbiter = app.test_taps[0].arbiter
        arbiter.feed(RawEvent("key_down", False, 1.0, key="escape"))
        arbiter.feed(RawEvent("key_down", False, 1.3, key="escape"))
        assert pump(lambda: app.shown_state == "stopped")
        assert not any(call[0] == "click" for call in app.controller.calls)
    finally:
        app.shutdown()


def test_user_input_during_a_task_shows_paused(qt):
    from spelunking.arbiter import RawEvent

    script = {"go": [("confirm", {"summary": "Send it?"})]}
    app = make_app(script)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        app.bar.approve_button.click()
        arbiter = app.test_taps[0].arbiter
        arbiter.feed(RawEvent("mouse_down", False, 2.0))
        assert app.manager.session.gate.stale
    finally:
        app.shutdown()


def test_missing_permissions_refuse_instructions_and_say_why(qt):
    shell = FakeShell(missing=["Accessibility", "Screen Recording"])
    app = make_app(shell=shell)
    try:
        assert shell.requested == [["Accessibility", "Screen Recording"]]
        assert "Accessibility and Screen Recording" in app.bar.notice_text.text()
        submit(app, "open Safari")
        pump(lambda: False, timeout=0.3)
        assert app.manager.session is None
    finally:
        app.shutdown()


def test_no_tap_means_no_actions_on_the_real_mac(qt):
    app = make_app(tap_starts=False)
    try:
        # With the two main permissions on, the one thing left to ask for is Input Monitoring.
        assert app.test_shell.requested == [["Input Monitoring"]]
        submit(app, "open Safari")
        pump(lambda: False, timeout=0.3)
        assert app.manager.session is None
        notice = app.bar.notice_text.text()
        assert "watch" in notice and "Input Monitoring" in notice
    finally:
        app.shutdown()


def test_settings_apply_and_are_saved(qt):
    app = make_app()
    try:
        new = Config(settle_scale=0.0, hotkey="cmd+shift+k", mouse_speed="fast", custom_instructions="Use Safari.")
        app.apply_config(new)
        assert load().hotkey == "cmd+shift+k" and load().custom_instructions == "Use Safari."
        assert app.manager.config.mouse_speed == "fast"
        from spelunking.arbiter import RawEvent

        hotkeys = []
        app.toggle_bar = lambda: hotkeys.append(True)
        app.signals.hotkey.disconnect()
        app.signals.hotkey.connect(app.toggle_bar)
        app.test_taps[0].arbiter.feed(RawEvent("key_down", False, 1.0, key="k", mods=frozenset({"cmd", "shift"})))
        assert pump(lambda: hotkeys == [True])
    finally:
        app.shutdown()


def test_caption_style_is_remembered(qt):
    app = make_app()
    try:
        app.bridge.set_caption_style("yellow", "#102030")
        assert pump(lambda: load().caption_text_color == "yellow")
        assert load().caption_background_color == "#102030"
    finally:
        app.shutdown()


def test_voice_instruction_goes_through_the_same_path(qt):
    app = make_app()
    try:
        app.signals.heard.emit("open the report")
        assert pump(lambda: app.manager.session is not None and app.manager.session.brain.sent == ["open the report"])
    finally:
        app.shutdown()


def test_errors_reach_the_bar_and_the_overlay(qt):
    app = make_app()
    try:
        app.bridge.on_error("Claude Code is not signed in.")
        assert pump(lambda: "not signed in" in app.bar.notice_text.text())
        assert app.overlay.caption_text and "not signed in" in app.overlay.caption_text
    finally:
        app.shutdown()


def test_welcome_names_the_hotkey_and_the_tray_icon_draws(qt):
    from spelunking.app import _tray_icon

    app = make_app()
    try:
        welcome = app._welcome()
        assert "ctrl+alt+space" in welcome and "Esc twice" in welcome and "\u2014" not in welcome
    finally:
        app.shutdown()
    icon = _tray_icon()
    assert not icon.isNull() and icon.isMask()


def test_esc_twice_with_nothing_running_stays_quiet(qt):
    from spelunking.arbiter import RawEvent

    app = make_app()
    try:
        submit(app, "one")
        assert pump(lambda: app.manager.session is not None)
        app.manager.session.brain.busy = False
        app.bridge.on_state("idle")
        pump(lambda: False, timeout=0.05)
        arbiter = app.test_taps[0].arbiter
        arbiter.feed(RawEvent("key_down", False, 1.0, key="escape"))
        arbiter.feed(RawEvent("key_down", False, 1.3, key="escape"))
        pump(lambda: False, timeout=0.3)
        assert app.overlay.caption_text is None  # no "Stopped." for a task that was not running
    finally:
        app.shutdown()


def test_stopping_a_running_task_says_so(qt):
    script = {"go": [("confirm", {"summary": "Send it?"})]}
    app = make_app(script)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        app.bar.stop_button.click()
        assert pump(lambda: app.overlay.caption_text == "Stopped.")
    finally:
        app.shutdown()


def test_asking_for_the_bar_cuts_short_what_spelunking_is_typing(qt):
    # Before the keyboard has even moved to the bar, the typing has to stop.
    typer = SlowTyper()
    app = make_app({"go": [("screenshot", {}), ("type_text", {"text": "x" * 3000})]}, controller=typer)
    try:
        app.bar.focus_input = lambda: None  # the keyboard has not arrived yet
        submit(app, "go")
        assert pump(lambda: typer.typed > 20)
        app.toggle_bar()
        assert pump(lambda: len(app.manager.session.brain.results) == 2)
        name, result = app.manager.session.brain.results[1]
        assert name == "type_text" and result["is_error"]
        assert "Cut short" in result["content"][0]["text"]
        assert typer.typed < 3000
    finally:
        app.shutdown()


def test_a_stop_right_after_return_drops_the_instruction(qt):
    made = []

    def remember(cfg, runner, listener, prompt):
        made.append(FakeBrain(runner, listener, prompt))
        return made[-1]

    app = make_app()
    try:
        app.backends.make_brain = remember
        app.manager._make_brain = remember
        app.bar.focus_changed.emit(True)  # typed in the bar, so focus is handed back first
        submit(app, "delete the folder")
        app.stop()  # Esc twice or the Stop button, before the instruction has left
        pump(lambda: False, timeout=0.5)
        assert all(brain.sent == [] for brain in made)
    finally:
        app.shutdown()


def test_noise_heard_by_the_microphone_changes_nothing(qt):
    # With the mic on, a cough or the keyboard itself comes back as a noise tag.
    # It must not take the keyboard away from someone typing in the bar.
    app = make_app()
    try:
        app.bar.set_notice("Voice is on.")
        app.bar.focus_changed.emit(True)
        for noise in ("(keyboard clicking)", "[BLANK_AUDIO]", "Thank you.", "  "):
            app.signals.heard.emit(noise)
        pump(lambda: False, timeout=0.4)
        assert app.test_shell.activated == []
        assert app.manager.session is None
        assert app.bar.notice_text.text() == "Voice is on."
    finally:
        app.shutdown()


TWO_LONG_STEPS = {"go": [("screenshot", {}), ("type_text", {"text": "x" * 3000}), ("screenshot", {}),
                         ("type_text", {"text": "y" * 3000})]}


def app_with_pointer(script=TWO_LONG_STEPS):
    """A running app whose pointer position the test sets. Starts away from the bar."""
    typer = SlowTyper()
    app = make_app(script, controller=typer, config=Config(settle_scale=0.0, idle_resume_s=0.2))
    where = {"pos": QtCore.QPoint(-50, -50)}
    app._pointer = lambda: where["pos"]
    return app, typer, where


def user_moves_mouse(app):
    from spelunking.arbiter import RawEvent

    app.test_taps[0].arbiter.feed(RawEvent("mouse_move", False, time.monotonic(), dx=30, dy=0))


def test_the_bar_takes_clicks_for_as_long_as_the_users_pointer_rests_on_it(qt):
    app, typer, where = app_with_pointer()
    try:
        shell = app.test_shell
        submit(app, "go")
        assert pump(lambda: typer.typed > 20 and shell.click_through[-1:] == [True])
        where["pos"] = app.bar.frameGeometry().center()  # onto the bar, and stays there
        user_moves_mouse(app)
        assert pump(lambda: app.shown_state == "paused" and shell.click_through[-1] is False)
        pump(lambda: False, timeout=0.7)  # well past the usual pause
        assert app.shown_state == "paused" and shell.click_through[-1] is False
        assert "pointer" in app.bar.input.placeholderText()
        app.bar.stop_button.click()
        assert pump(lambda: app.shown_state == "stopped")
    finally:
        app.shutdown()


def test_spelunking_carries_on_once_the_pointer_leaves_the_bar(qt):
    app, typer, where = app_with_pointer()
    try:
        shell = app.test_shell
        submit(app, "go")
        assert pump(lambda: typer.typed > 20)
        where["pos"] = app.bar.frameGeometry().center()
        user_moves_mouse(app)
        assert pump(lambda: app.shown_state == "paused")
        where["pos"] = QtCore.QPoint(-50, -50)
        user_moves_mouse(app)
        assert pump(lambda: shell.click_through[-1] is True and not app.manager.paused)
    finally:
        app.shutdown()


class SlowClicker(FakeController):
    """A click that takes a second and cannot be cut short."""

    def __init__(self):
        super().__init__()
        self.clicking = False

    def click(self, x, y, button="left", count=1, mods=frozenset()):
        self.clicking = True
        time.sleep(1.0)
        super().click(x, y, button, count, mods)


def test_the_bar_turns_solid_the_moment_the_user_moves_not_at_the_next_poll(qt):
    clicker = SlowClicker()
    app = make_app({"go": [("screenshot", {}), ("click", {"x": 10, "y": 10})]}, controller=clicker)
    try:
        shell = app.test_shell
        submit(app, "go")
        assert pump(lambda: clicker.clicking and shell.click_through[-1:] == [True])
        for timer in app._timers:
            timer.stop()  # nothing but the user's own movement may refresh the bar now
        user_moves_mouse(app)
        assert pump(lambda: shell.click_through[-1] is False, timeout=0.4)
    finally:
        app.shutdown()


def test_an_instruction_from_the_bar_is_not_left_waiting_on_the_pointer(qt):
    # Click into the bar, type a new instruction, press Return, pointer still on the bar.
    app, typer, where = app_with_pointer()
    try:
        submit(app, "go")
        assert pump(lambda: typer.typed > 20)
        where["pos"] = app.bar.frameGeometry().center()
        user_moves_mouse(app)
        assert pump(lambda: app.manager.paused and app.shown_state == "paused")
        submit(app, "go")
        pump(lambda: False, timeout=0.5)
        assert not app.manager.paused
    finally:
        app.shutdown()


def test_spelunking_waits_while_settings_is_open(qt, monkeypatch):
    # The dialog has the keyboard. Anything Spelunking typed would land in it and be saved.
    import spelunking.app as app_module

    seen = {}

    class FakeDialog:
        quit_requested = False

        def __init__(self, config):
            pass

        def exec(self):
            seen["paused"] = app.manager.paused
            seen["stale"] = app.manager.session.gate.stale
            return 0

    monkeypatch.setattr(app_module, "SettingsDialog", FakeDialog)
    app = make_app()
    try:
        submit(app, "one")
        assert pump(lambda: app.manager.session is not None)
        app.manager.session.gate.mark_fresh()
        app._open_settings()
        assert seen == {"paused": True, "stale": True}
        assert not app.manager.paused
    finally:
        app.shutdown()


def test_a_closed_terminal_window_or_a_kill_quits_in_order(qt, monkeypatch):
    # Dying on the spot would skip shutdown, and with it letting go of a held
    # mouse button or modifier key.
    import signal

    import spelunking.app as app_module

    app = make_app()
    real_qt = app.qt
    try:
        installed, quits = {}, []
        monkeypatch.setattr(app_module.signal, "signal", lambda sig, handler: installed.__setitem__(sig, handler))

        class Quitter:
            def quit(self):
                quits.append(True)

        app.qt = Quitter()
        app._install_signals()
        assert set(installed) == {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
        for sig in (signal.SIGTERM, signal.SIGHUP):
            installed[sig](sig, None)
        assert quits == [True, True]
    finally:
        app.qt = real_qt
        app.shutdown()


def test_a_task_is_stopped_when_spelunking_can_no_longer_see_the_user(qt):
    # Without the tap there is no Esc twice, no yielding to the mouse, and the
    # bar never turns solid, so Stop cannot be clicked either.
    typer = SlowTyper()
    app = make_app(TWO_LONG_STEPS, controller=typer)
    try:
        submit(app, "go")
        assert pump(lambda: typer.typed > 20)
        app.test_taps[0].available = False  # the tap has died
        assert pump(lambda: app.shown_state == "stopped")
        assert typer.typed < 3000
        assert "lost sight" in app.bar.notice_text.text()
    finally:
        app.shutdown()


# -- the sign-in policy travels from the app to the Claude session -----------


def _stand_in_mac_modules(monkeypatch):
    """Let code that imports the Mac backends run anywhere, touching nothing."""
    import sys
    import types

    for name, attrs in (("capture", ("QuartzScreen",)), ("input", ("QuartzController",)), ("tap", ("EventTap",))):
        module = types.ModuleType(f"spelunking.mac.{name}")
        for attr in attrs:
            setattr(module, attr, lambda *args, **kwargs: None)
        monkeypatch.setitem(sys.modules, f"spelunking.mac.{name}", module)


def test_a_live_app_builds_its_backends_with_the_policy_it_was_given(qt, monkeypatch):
    from spelunking import app as app_module

    seen = {}

    def backends_for(config, log, policy=None):
        seen["policy"] = policy
        return app_module.Backends(FakeController(), FakeScreen(GEO),
                                   lambda cfg, runner, listener, prompt: FakeBrain(runner, listener, prompt),
                                   FakeShell(), None, live=False)

    monkeypatch.setattr(app_module, "mac_backends", backends_for)
    marker = object()
    app = app_module.SpelunkingApp(Config(settle_scale=0.0), sleep=instant, policy=marker)
    app.setup()
    try:
        assert seen["policy"] is marker
    finally:
        app.shutdown()


def test_the_mac_backends_build_a_session_that_asks_the_policy_first(monkeypatch):
    from fakes import FakePolicy, RecordingListener, forbid_real_sessions
    from spelunking import app as app_module
    from spelunking.gate import Gate
    from spelunking.policy import SignInRefused
    from spelunking.tools import NullOverlay, ToolRunner

    forbid_real_sessions(monkeypatch)
    _stand_in_mac_modules(monkeypatch)
    monkeypatch.setattr(app_module, "MacShell", FakeShell)
    policy = FakePolicy()
    policy.refuse_start = "not on this copy"
    backends = app_module.mac_backends(Config(), lambda line: None, policy)
    runner = ToolRunner(FakeController(), FakeScreen(GEO), Gate(), NullOverlay(), None, Config(),
                        opener=lambda kind, value: None)
    listener = RecordingListener()
    brain = backends.make_brain(Config(), runner, listener, "PROMPT")
    with pytest.raises(SignInRefused):
        asyncio.run(brain.start())
    assert policy.calls and policy.calls[0][0] == "before_start"
    assert listener.errors == ["not on this copy"]


def test_the_mac_backends_cannot_be_built_without_a_policy(monkeypatch):
    from spelunking import app as app_module

    _stand_in_mac_modules(monkeypatch)
    monkeypatch.setattr(app_module, "MacShell", FakeShell)
    with pytest.raises(TypeError):
        app_module.mac_backends(Config(), lambda line: None)
    with pytest.raises(TypeError, match="sign-in policy"):
        app_module.mac_backends(Config(), lambda line: None, None)


def test_a_live_app_that_was_given_no_policy_does_not_start(qt, monkeypatch):
    from spelunking import app as app_module

    _stand_in_mac_modules(monkeypatch)
    monkeypatch.setattr(app_module, "MacShell", FakeShell)
    app = app_module.SpelunkingApp(Config(settle_scale=0.0), sleep=instant)
    with pytest.raises(TypeError, match="sign-in policy"):
        app.setup()


# -- the usage line ---------------------------------------------------------------


def test_usage_appears_on_the_bar_after_a_task_and_can_be_switched_off(qt):
    for show in (True, False):
        app = make_app(config=Config(settle_scale=0.0, show_usage=show))
        try:
            app.bridge.on_usage(TaskUsage(0.002, 6100, "test label"))
            assert pump(lambda: app.meter.tasks == 1)
            expected = "Last task about $0.002 · $0.002 since launch · test label" if show else ""
            assert app.bar.usage_text.text() == expected and app.bar.usage_text.isHidden() is (not show)
        finally:
            app.shutdown()


def test_saving_settings_shows_or_hides_the_usage_line_and_the_total_keeps_counting(qt):
    import dataclasses

    from spelunking.config import home

    app = make_app()
    try:
        app.bridge.on_usage(TaskUsage(0.002, 6100, "test label"))
        assert pump(lambda: app.meter.tasks == 1) and not app.bar.usage_text.isHidden()
        app.apply_config(dataclasses.replace(app.config, show_usage=False))
        assert app.bar.usage_text.isHidden() and load().show_usage is False
        app.bridge.on_usage(TaskUsage(0.003, 100, "test label"))
        assert pump(lambda: app.meter.tasks == 2) and app.bar.usage_text.isHidden()
        app.apply_config(dataclasses.replace(app.config, show_usage=True))
        assert app.bar.usage_text.text() == "Last task about $0.003 · $0.005 since launch · test label"
        logged = (home() / "spelunking.log").read_text()
        assert "usage task_usd=0.0020 tokens=6100 total_usd=0.0020 tasks=1" in logged
        assert "usage task_usd=0.0030 tokens=100 total_usd=0.0050 tasks=2" in logged
        assert "test label" not in logged
    finally:
        app.shutdown()


def test_a_task_run_through_the_app_puts_its_usage_on_the_bar(qt):
    class Metered(ScriptedBrain):
        async def _run(self, text):
            self.listener.on_usage(TaskUsage(0.0326, 41000, "billed to your API account"))
            await super()._run(text)

    from spelunking.app import Backends, SpelunkingApp

    backends = Backends(FakeController(), FakeScreen(GEO),
                        lambda cfg, runner, listener, prompt: Metered(runner, listener, {"go": [("screenshot", {})]}),
                        FakeShell(), None, live=False)
    app = SpelunkingApp(Config(settle_scale=0.0), backends=backends, sleep=instant)
    app.setup()
    try:
        settle_focus(app)
        submit(app, "go")
        assert pump(lambda: app.meter.tasks == 1)
        assert app.bar.usage_text.text() == "Last task about $0.033 · $0.033 since launch · billed to your API account"
    finally:
        app.shutdown()
