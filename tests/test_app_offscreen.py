"""The whole app wired together, with stand-in backends and no display."""

import asyncio
import dataclasses
import os
import threading
import time
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6.QtWidgets")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

from fakes import FakeBrain, SlowTyper  # noqa: E402
from helpers import FakeClock  # noqa: E402
from orb_fixtures import write_orb  # noqa: E402
from spelunking.brain import ScriptedBrain  # noqa: E402
from spelunking.config import Config, load  # noqa: E402
from spelunking.control import FakeController  # noqa: E402
from spelunking.geometry import ScreenGeometry  # noqa: E402
from spelunking.screen import FakeScreen  # noqa: E402
from spelunking.usage import TaskUsage  # noqa: E402
from spelunking.voice.attention import Heard  # noqa: E402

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
        self.orb_click_through = []
        self.windows = {}
        self.motion_reduced = False
        self.dark = False
        self.front = (4242, "Safari")

    def prepare(self):
        pass

    def style(self, bar, overlay, orb=None):
        self.windows = {"bar": bar, "overlay": overlay, "orb": orb}
        return [11, 12] if orb is None else [11, 12, 13]

    def reduce_motion(self):
        return self.motion_reduced

    def screen_dark(self):
        return self.dark

    def frontmost(self):
        return self.front

    def activate(self, pid):
        self.activated.append(pid)
        return True

    def activate_self(self):
        self.self_activations += 1

    def set_click_through(self, window, on):
        orb = self.windows.get("orb")
        (self.orb_click_through if orb is not None and window is orb else self.click_through).append(on)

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


class RecordingScriptedBrain(ScriptedBrain):
    """A scripted brain that also remembers what it was sent, as FakeBrain does."""

    def __init__(self, runner, listener, script):
        super().__init__(runner, listener, script)
        self.sent = []

    async def send(self, text):
        self.sent.append(text)
        await super().send(text)


def make_app(script=None, shell=None, tap_starts=True, live=True, config=None, controller=None, picture=False,
             sleep=instant):
    from spelunking.app import Backends, SpelunkingApp
    from spelunking.config import home

    if picture:
        # A prepared picture in the settings folder is what turns the orb on.
        home().mkdir(parents=True, exist_ok=True)
        write_orb(home() / "orb.png")
    shell = shell or FakeShell()
    taps = []

    def make_brain(cfg, runner, listener, prompt):
        if script is None:
            return FakeBrain(runner, listener, prompt)
        return RecordingScriptedBrain(runner, listener, script)

    def make_tap(arbiter):
        taps.append(FakeTap(arbiter, tap_starts))
        return taps[-1]

    backends = Backends(controller or FakeController(), FakeScreen(GEO), make_brain, shell, make_tap, live=live)
    app = SpelunkingApp(config or Config(settle_scale=0.0), backends=backends, sleep=sleep)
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


def hear(app, text, started=None, ended=None):
    """What the microphone does when it has heard a phrase: by default one that took a
    second to say and ended just now."""
    ended = app._clock() if ended is None else ended
    app.signals.heard.emit(Heard(text, ended - 1.0 if started is None else started, ended))


def fold_now(app):
    """Let the text field's six seconds pass, then let the app look again."""
    clock = app._clock
    app._clock = lambda: clock() + 6.1
    app._refresh_state()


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
    app = make_app(config=Config(settle_scale=0.0, voice_addressing="all"))
    try:
        hear(app, "open the report")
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
    app = make_app(config=Config(settle_scale=0.0, voice_addressing="all"))
    try:
        app.bar.set_notice("Voice is on.")
        app.bar.focus_changed.emit(True)
        for noise in ("(keyboard clicking)", "[BLANK_AUDIO]", "Thank you.", "  "):
            hear(app, noise)
        pump(lambda: False, timeout=0.4)
        assert app.test_shell.activated == []
        assert app.manager.session is None
        assert app.bar.notice_text.text() == "Voice is on."
    finally:
        app.shutdown()


TWO_LONG_STEPS = {"go": [("screenshot", {}), ("type_text", {"text": "x" * 3000}), ("screenshot", {}),
                         ("type_text", {"text": "y" * 3000})]}


def app_with_pointer(script=TWO_LONG_STEPS, picture=False):
    """A running app whose pointer position the test sets. Starts away from the bar."""
    typer = SlowTyper()
    app = make_app(script, controller=typer, config=Config(settle_scale=0.0, idle_resume_s=0.2), picture=picture)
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

        def __init__(self, config, judge=""):
            seen["judge"] = judge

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
        assert seen == {"judge": "rules", "paused": True, "stale": True}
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


# -- the orb ------------------------------------------------------------------


def test_with_no_picture_the_app_is_as_before(qt):
    app = make_app()
    try:
        assert app.orb is None and app.bar.revealed and app.backends.exclude_ids == [11, 12]
        fold_now(app)
        assert app.bar.revealed and app.test_shell.click_through == []
    finally:
        app.shutdown()


def test_a_picture_in_the_home_folder_becomes_the_orb(qt):
    app = make_app(picture=True)
    try:
        assert app.orb is not None and app.backends.exclude_ids == [11, 12, 13]
        assert app.bar.revealed                       # shown at the start, so a new user sees where to type
        fold_now(app)
        assert not app.bar.revealed and app.test_shell.click_through[-1] is True
        assert app.overlay._anchor == app.orb.y()
    finally:
        app.shutdown()


def test_the_hotkey_a_click_on_the_orb_and_escape(qt):
    app = make_app(picture=True)
    try:
        fold_now(app)
        app.toggle_bar()
        assert pump(lambda: app.bar.revealed and app._bar_focused)
        assert app.test_shell.click_through[-1] is False and app.overlay._anchor == app.bar.y()
        QtTest.QTest.keyClick(app.bar.input, Key.Key_Escape)
        app._refresh_state()
        assert not app.bar.revealed
        app.orb.clicked.emit()
        assert pump(lambda: app.bar.revealed and app._bar_focused)
    finally:
        app.shutdown()


def test_both_windows_let_clicks_through_while_it_works_and_the_orb_keeps_its_strength(qt):
    app, typer, where = app_with_pointer(picture=True)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "acting")
        assert app.test_shell.orb_click_through[-1] is True and app.test_shell.click_through[-1] is True
        assert app.orb.windowOpacity() == 1.0 and abs(app.bar.windowOpacity() - 0.62) < 0.01
        assert app.orb.state == "acting"
    finally:
        app.shutdown()


def test_the_orb_pulses_once_per_click_and_keystroke(qt):
    app = make_app({"go": [("screenshot", {}), ("click", {"x": 10, "y": 10}), ("type_text", {"text": "hi"})]},
                   picture=True)
    try:
        pulses = []
        app.orb.pulse = lambda: pulses.append(1)
        submit(app, "go")
        assert pump(lambda: len(pulses) == 2)
        assert pump(lambda: app.shown_state == "idle" and not app.manager.busy)
        assert len(pulses) == 2                       # the screenshot made none, and nothing came after
    finally:
        app.shutdown()


def test_orb_off_in_settings_means_no_orb(qt):
    app = make_app(picture=True, config=Config(settle_scale=0.0, orb=False))
    try:
        assert app.orb is None and app.bar.revealed
    finally:
        app.shutdown()


def test_a_picture_that_cannot_be_used_says_why_and_the_bar_stays(qt):          # Review Focus 4
    from PIL import Image
    from spelunking.config import home

    home().mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(home() / "orb.png")
    app = make_app()
    try:
        assert app.orb is None and app.bar.revealed
        assert "cannot be the orb: it is not square. Showing the bar instead." in app.bar.notice_text.text()
    finally:
        app.shutdown()


def test_a_broken_orb_leaves_the_bar_and_one_log_line(qt):
    from spelunking.config import home

    app = make_app(picture=True)
    try:
        app.orb.failed.emit("ZeroDivisionError")
        assert pump(lambda: app.orb is None)
        fold_now(app)
        assert app.bar.revealed
        assert "orb stopped: ZeroDivisionError" in (home() / "spelunking.log").read_text()
    finally:
        app.shutdown()


def test_reduce_motion_and_a_dark_screen_reach_the_orb(qt):
    shell = FakeShell()
    shell.motion_reduced = True
    app = make_app(picture=True, shell=shell)
    try:
        assert app.orb._thread is None                 # still: no frame thread
    finally:
        app.shutdown()


# -- the microphone acts only on speech that is meant for it -------------------

ASK = {"go": [("confirm", {"summary": "Send it?"}), ("click", {"x": 10, "y": 10})]}


class FakeJudge:
    name = "fake"

    def __init__(self, answer=True, hold=None):
        self.answer, self.hold, self.asked = answer, hold, []

    def is_request(self, asked):
        self.asked.append(asked)
        if self.hold is not None:
            self.hold.wait(5)
        return self.answer


class FakeWatch:
    def __init__(self, busy=(True, False)):
        self.busy = busy
        self.stopped = False

    def busy_between(self, started, ended):
        return self.busy

    def holder(self):
        return "us.zoom.xos" if self.busy[0] else ""

    def start(self): ...

    def stop(self):
        self.stopped = True


def voice_app(mode="name", script=None, sleep=instant, picture=False, **settings):
    return make_app(script, config=Config(settle_scale=0.0, voice_addressing=mode, **settings), sleep=sleep,
                    picture=picture)


def sent(app):
    session = app.manager.session
    return [] if session is None else list(session.brain.sent)


def clicked(app):
    return any(call[0] == "click" for call in app.controller.calls)


def quiet(app, seconds=0.25):
    pump(lambda: False, timeout=seconds)


def test_without_its_name_nothing_is_sent_and_with_it_the_rest_is(qt):
    app = voice_app()
    try:
        hear(app, "open the report")
        quiet(app)
        assert app.manager.session is None
        hear(app, "Spelunking, open the report.")
        assert pump(lambda: sent(app) == ["open the report"])
    finally:
        app.shutdown()


def test_the_name_alone_opens_eight_seconds_for_the_next_phrase(qt):       # Review Focus 1
    app = voice_app(keep_listening_s=0)   # the name's seconds; the conversation window has its own tests
    try:
        hear(app, "Hey, Spelunking.", 100.0, 101.0)
        hear(app, "open the report", 103.0, 104.0)
        assert pump(lambda: sent(app) == ["open the report"])
        hear(app, "Spelunking", 200.0, 201.0)
        hear(app, "close it", 209.5, 210.5)             # begun 8.5 s after the name ended
        quiet(app)
        assert sent(app) == ["open the report"]
    finally:
        app.shutdown()


def test_overheard_speech_neither_approves_nor_turns_a_question_down(qt):     # Review Focus 2
    app = voice_app(script=ASK)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        for overheard in ("yeah sure", "what time is lunch", "open the other one instead"):
            hear(app, overheard)
        quiet(app)
        assert app.shown_state == "confirm" and not clicked(app)
        hear(app, "Spelunking, yes")
        assert pump(lambda: clicked(app))
    finally:
        app.shutdown()


def test_a_plain_no_turns_the_question_down_without_the_name(qt):
    app = voice_app(script=ASK)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        hear(app, "no, don't")
        assert pump(lambda: app.shown_state == "idle" and not app.manager.busy)
        assert not clicked(app)
    finally:
        app.shutdown()


def test_stop_needs_no_name_and_does_nothing_when_idle(qt):
    app, typer, where = app_with_pointer()
    try:
        hear(app, "stop")
        quiet(app)
        assert app.manager.session is None
        submit(app, "go")
        assert pump(lambda: app.shown_state == "acting")
        hear(app, "stop")
        assert pump(lambda: app.shown_state == "stopped")
    finally:
        app.shutdown()


def test_smart_sends_what_the_judge_takes_and_drops_the_rest(qt):
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True)
        hear(app, "open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert app.judge.asked[0].text == "open the report"
        app.judge = FakeJudge(False)
        hear(app, "did you call him back")
        quiet(app)
        assert sent(app) == ["open the report"]
        assert app.judge.asked[0].last_instruction == "open the report"
    finally:
        app.shutdown()


def test_a_judge_that_never_answers_holds_nothing_up(qt, monkeypatch):         # Review Focus 3
    monkeypatch.setattr("spelunking.app.JUDGE_WAIT_S", 0.05)
    hold = threading.Event()
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")
        quiet(app)
        assert app.manager.session is None
        hear(app, "Spelunking, open mail")
        assert pump(lambda: sent(app) == ["open mail"])
        hold.set()
        quiet(app)
        assert sent(app) == ["open mail"]            # the late yes is not used
    finally:
        hold.set()
        app.shutdown()


def test_a_question_that_appears_while_the_judge_thinks_wins(qt):
    hold = threading.Event()
    app = voice_app("smart", script=ASK)
    try:
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        hold.set()
        quiet(app)
        assert app.shown_state == "confirm" and sent(app) == ["go"]
    finally:
        hold.set()
        app.shutdown()


def test_a_stop_before_the_judge_answers_wins(qt):
    hold = threading.Event()
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")
        assert pump(lambda: len(app.judge.asked) == 1)
        app.stop()
        hold.set()
        quiet(app)
        assert sent(app) == []
    finally:
        hold.set()
        app.shutdown()


def test_an_early_no_stops_a_task_the_judge_started(qt):
    # A real sleep, so the task is still waiting, with no click or keystroke yet, when the no comes.
    app = voice_app("smart", script={"open the report": [("wait", {"seconds": 8})]}, sleep=asyncio.sleep)
    try:
        app.judge = FakeJudge(True)
        hear(app, "open the report")
        assert pump(lambda: app.shown_state == "acting")
        app.judge = FakeJudge(False)
        hear(app, "no")
        assert pump(lambda: app.shown_state == "stopped")
        assert app.judge.asked == []                  # the rules stopped it; nobody was asked
    finally:
        app.shutdown()


def test_after_its_first_click_a_no_no_longer_stops_what_the_judge_started(qt):
    script = {"open the report": [("click", {"x": 10, "y": 10}), ("wait", {"seconds": 8})]}
    app = voice_app("smart", script=script, sleep=asyncio.sleep)
    try:
        app.judge = FakeJudge(True)
        hear(app, "open the report")
        assert pump(lambda: clicked(app) and app._judge_started is None)   # the app has seen the click too
        app.judge = FakeJudge(False)
        hear(app, "no")
        assert pump(lambda: len(app.judge.asked) == 1)
        quiet(app)
        assert app.shown_state == "acting"
    finally:
        app.stop()
        app.shutdown()


def test_while_another_app_has_the_microphone_only_the_name_counts(qt):
    app = voice_app("smart")
    try:
        app.judge, app.watch = FakeJudge(True), FakeWatch()
        hear(app, "open the report")
        quiet(app)
        assert app.manager.session is None and app.judge.asked == []
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
    finally:
        app.shutdown()


def test_the_call_rule_can_be_switched_off(qt):
    app = voice_app("smart", voice_quiet_on_calls=False)
    try:
        app.judge, app.watch = FakeJudge(True), FakeWatch()
        hear(app, "open the report")
        assert pump(lambda: sent(app) == ["open the report"])
    finally:
        app.shutdown()


def test_sound_playing_counts_only_when_that_rule_is_on(qt):
    app = voice_app("smart", voice_quiet_when_playing=True)
    try:
        app.judge, app.watch = FakeJudge(True), FakeWatch(busy=(False, True))
        hear(app, "open the report")
        quiet(app)
        assert app.manager.session is None and app.judge.asked == []
        app.apply_config(Config(settle_scale=0.0, voice_addressing="smart"))
        hear(app, "open the report")
        assert pump(lambda: sent(app) == ["open the report"])
    finally:
        app.shutdown()


def test_nothing_that_was_said_reaches_the_log(qt):
    from spelunking.config import home

    app = voice_app("smart")
    try:
        app.judge = FakeJudge(False)
        hear(app, "what time is lunch")
        assert pump(lambda: len(app.judge.asked) == 1)
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        app.apply_config(Config(settle_scale=0.0))
        hear(app, "what time is dinner")
        quiet(app)
    finally:
        app.shutdown()
    log = (home() / "spelunking.log").read_text()
    assert "voice: drop name_only" in log and "voice: pass name" in log and "voice: judge no " in log
    assert "lunch" not in log and "dinner" not in log and "report" not in log


def test_everything_mode_is_as_before(qt):
    app = voice_app("all", script=ASK)
    try:
        hear(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        hear(app, "yes")
        assert pump(lambda: clicked(app))
        assert app.watch is None
    finally:
        app.shutdown()


def test_the_question_says_how_to_approve_by_voice_while_the_microphone_is_on(qt):
    app = voice_app()
    try:
        app._voice_changed(mic_on=True)
        assert app.bar.confirm_hint.text() == 'Say "Spelunking, yes", or click Approve.'
        app._voice_changed(mic_on=False)
        assert app.bar.confirm_hint.text() == ""
        app.apply_config(Config(settle_scale=0.0, voice_addressing="all"))
        app._voice_changed(mic_on=True)
        assert app.bar.confirm_hint.text() == ""       # in Everything a plain yes still approves
    finally:
        app.shutdown()


def test_the_first_time_the_microphone_goes_on_a_note_explains_the_name(qt):
    from spelunking.config import load

    app = voice_app()
    try:
        app._voice_changed(mic_on=True)
        assert app.bar.notice_text.text() == ('Voice now waits for its name. Say "Spelunking, ..." first, '
                                              "or change this in Settings.")
        assert load().voice_note_seen is True
        app.bar.set_notice("")
        app._voice_changed(mic_on=True)
        assert app.bar.notice_text.text() == ""
    finally:
        app.shutdown()


def test_the_note_is_for_name_only(qt):
    from spelunking.config import load

    for mode in ("smart", "all"):
        app = voice_app(mode)
        try:
            app._voice_changed(mic_on=True)
            assert app.bar.notice_text.text() == "" and load().voice_note_seen is False
        finally:
            app.shutdown()


def test_the_microphone_being_on_starts_the_watch_and_off_stops_it(qt):
    app = voice_app()
    try:
        assert app.watch is None
        app._voice_changed(mic_on=True)
        watch = app.watch
        assert watch is not None and watch._thread.name == "spelunking-micwatch"
        app._voice_changed(mic_on=False)
        assert app.watch is None and watch._thread is None
    finally:
        app.shutdown()


def test_a_pause_mark_shows_while_another_app_has_the_microphone(qt):
    app = voice_app(picture=True)
    try:
        app.watch = FakeWatch()
        app._voice_changed(mic_on=True)
        app._watch_screen()
        assert app.bar.mic_button.paused is True
        assert app.bar.mic_button.toolTip() == "Another app has the microphone (us.zoom.xos). Say the name first."
        assert (app.orb._mic, app.orb._yielding) == (True, True)
        app.watch.busy = (False, False)
        app._watch_screen()
        assert app.bar.mic_button.paused is False and app.bar.mic_button.toolTip() == "Microphone"
        assert (app.orb._mic, app.orb._yielding) == (True, False)
    finally:
        app.shutdown()


def test_the_orb_wakes_for_its_name_and_flares_when_it_takes_speech(qt):
    app = voice_app(picture=True, keep_listening_s=0)   # this is about the name, not the window
    try:
        hear(app, "Spelunking")
        assert pump(lambda: app.orb._awake)
        hear(app, "open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert app.orb._awake is False and app.orb._flare_until > 0.0
    finally:
        app.shutdown()


def test_shutting_down_does_not_wait_for_a_judge_that_is_still_thinking(qt):
    hold = threading.Event()
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")
        assert pump(lambda: len(app.judge.asked) == 1)
    finally:
        started = time.monotonic()
        app.shutdown()
        took = time.monotonic() - started
        hold.set()
    assert took < 2.0


def test_an_early_no_still_works_when_the_task_began_from_a_stopped_state(qt):
    # A new session reports "idle" as it starts. Coming from "stopped", that must
    # not be mistaken for the judge's task having ended.
    app = voice_app("smart", script={"open the report": [("wait", {"seconds": 8})]}, sleep=asyncio.sleep)
    try:
        app.judge = FakeJudge(True)
        hear(app, "open the report")
        assert pump(lambda: app.shown_state == "acting")
        app.stop()
        assert pump(lambda: app.shown_state == "stopped")
        app.apply_config(Config(settle_scale=0.0, voice_addressing="smart"))   # the next task gets a new session
        hear(app, "open the report")
        assert pump(lambda: app.shown_state == "acting")
        app.judge = FakeJudge(False)
        hear(app, "no")
        assert pump(lambda: app.shown_state == "stopped")
        assert app.judge.asked == []
    finally:
        app.shutdown()


def voice_lines():
    from spelunking.config import home

    lines = (home() / "spelunking.log").read_text().splitlines()
    return [line.split(" ", 2)[2] for line in lines if " voice: " in line]


def test_the_log_counts_a_run_of_the_same_voice_line_instead_of_repeating_it(qt):
    app = voice_app(keep_listening_s=0)
    try:
        app._clock = clock = FakeClock()
        for _ in range(5):
            hear(app, "what time is lunch")
        clock.t += 61.0                                  # a line a minute at least, so the log shows it went on
        hear(app, "and then we went home")
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        for _ in range(3):
            hear(app, "what time is dinner")
        quiet(app)
    finally:
        app.shutdown()
    assert voice_lines() == [
        "voice: drop name_only", "voice: drop name_only, 4 more", "voice: drop name_only", "voice: pass name",
        "voice: drop name_only", "voice: drop name_only, 2 more",
    ]


# -- the built-in orb, once it has been switched on ----------------------------

def test_once_switched_on_the_built_in_orb_shows_when_there_is_no_picture(qt, monkeypatch):
    monkeypatch.setattr("spelunking.app.BUILTIN_ORB_READY", True)
    app = make_app()
    try:
        assert app.orb is not None and app.backends.exclude_ids == [11, 12, 13]
        assert app.bar.notice_text.text() == ""
        fold_now(app)
        assert not app.bar.revealed
    finally:
        app.shutdown()


def test_once_switched_on_an_unusable_picture_gives_the_built_in_orb_and_says_so(qt, monkeypatch):
    from PIL import Image
    from spelunking.config import home

    monkeypatch.setattr("spelunking.app.BUILTIN_ORB_READY", True)
    home().mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(home() / "orb.png")
    app = make_app()
    try:
        assert app.orb is not None
        assert app.bar.notice_text.text().endswith("cannot be the orb: it is not square. Showing the built-in orb instead.")
    finally:
        app.shutdown()


def test_the_built_in_orb_is_off_until_its_look_is_approved():
    import spelunking.app as app_module

    assert app_module.BUILTIN_ORB_READY is False


# -- after the review ----------------------------------------------------------

def test_the_eight_seconds_run_from_the_end_of_the_name_to_the_start_of_the_next_phrase(qt):
    app = voice_app()
    try:
        app._clock = clock = FakeClock()
        clock.t = 101.4                                  # the name's words arrive a moment after it was said
        hear(app, "Spelunking.", 100.0, 101.0)
        clock.t = 119.0                                  # a long sentence, and the speech model takes its time
        said = "open the quarterly report and scroll down to the summary"
        hear(app, said, 103.0, 112.5)
        assert pump(lambda: sent(app) == [said])
    finally:
        app.shutdown()


def test_the_eight_seconds_are_for_one_phrase(qt):
    app = voice_app(keep_listening_s=0)   # the name's seconds; the conversation window has its own tests
    try:
        hear(app, "Spelunking.")
        hear(app, "open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        hear(app, "and then delete it")
        quiet(app)
        assert sent(app) == ["open the report"]
    finally:
        app.shutdown()


def test_a_question_closes_the_eight_seconds(qt):
    app = voice_app(script=ASK)
    try:
        hear(app, "Spelunking.")
        submit(app, "go")
        assert pump(lambda: app.shown_state == "confirm")
        hear(app, "yeah, sure")                          # overheard: nobody answered the question
        quiet(app)
        assert app.shown_state == "confirm" and not clicked(app)
        hear(app, "Spelunking, yes.")
        assert pump(lambda: clicked(app))
    finally:
        app.shutdown()


def test_a_judge_that_cannot_say_is_a_no(qt):
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(None)
        hear(app, "open the report")
        assert pump(lambda: len(app.judge.asked) == 1)
        quiet(app)
        assert app.manager.session is None
    finally:
        app.shutdown()


def test_a_spoken_stop_also_drops_what_is_still_with_the_judge(qt, monkeypatch):
    monkeypatch.setattr("spelunking.app.JUDGE_WAIT_S", 30.0)
    hold = threading.Event()
    app = voice_app("smart", script={"go": [("wait", {"seconds": 8})]}, sleep=asyncio.sleep)
    try:
        submit(app, "go")
        assert pump(lambda: app.shown_state == "acting")
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")
        assert pump(lambda: len(app.judge.asked) == 1)
        hear(app, "stop")
        assert pump(lambda: app.shown_state == "stopped")
        hold.set()
        quiet(app, 0.4)
        assert "open the report" not in sent(app) and app.shown_state == "stopped"
    finally:
        hold.set()
        app.stop()
        app.shutdown()


def test_what_the_judge_takes_does_not_use_up_the_eight_seconds(qt, monkeypatch):
    monkeypatch.setattr("spelunking.app.JUDGE_WAIT_S", 30.0)
    hold = threading.Event()
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True, hold)
        hear(app, "open the report")                     # said before the name, and still with the judge
        assert pump(lambda: len(app.judge.asked) == 1)
        hear(app, "Spelunking.")
        hold.set()
        assert pump(lambda: sent(app) == ["open the report"])
        app.judge = FakeJudge(False)
        hear(app, "scroll down")                         # this is the phrase the name was for
        assert pump(lambda: sent(app) == ["open the report", "scroll down"])
    finally:
        hold.set()
        app.shutdown()


def test_a_judge_that_is_stuck_does_not_pile_phrases_up(qt, monkeypatch):
    monkeypatch.setattr("spelunking.app.JUDGE_WAIT_S", 30.0)
    hold = threading.Event()
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True, hold)
        for word in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"):
            hear(app, f"open report {word}")
        assert pump(lambda: len(app.judge.asked) == 1)
        quiet(app, 0.1)
        assert len(app._judging) == 5                    # one with the judge, four in line
        assert "voice: judge busy" in voice_lines()
    finally:
        app._judging.clear()
        hold.set()
        app.shutdown()


def test_a_damaged_picture_starts_the_app_with_the_bar_and_says_why(qt):
    from orb_fixtures import damage_png
    from spelunking.config import home

    home().mkdir(parents=True, exist_ok=True)
    write_orb(home() / "orb.png")
    damage_png(home() / "orb.png")
    app = make_app()
    try:
        assert app.orb is None and app.bar.revealed
        assert "cannot be the orb: it is not a picture this app can read." in app.bar.notice_text.text()
    finally:
        app.shutdown()


def test_an_orb_that_cannot_be_built_leaves_the_bar(qt, monkeypatch):
    import spelunking.app as app_module
    from spelunking.config import home

    def broken(*args, **kwargs):
        raise MemoryError()

    monkeypatch.setattr(app_module, "OrbWindow", broken)
    app = make_app(picture=True)
    try:
        assert app.orb is None and app.bar.revealed
        fold_now(app)
        assert app.bar.revealed                          # with no orb the bar does not fold
        assert "orb stopped: MemoryError" in (home() / "spelunking.log").read_text()
    finally:
        app.shutdown()


def test_a_broken_orb_brings_a_folded_field_back(qt):
    app = make_app(picture=True)
    try:
        fold_now(app)
        assert not app.bar.revealed
        app.orb.failed.emit("ZeroDivisionError")
        assert pump(lambda: app.orb is None)
        assert app.bar.revealed and app.test_shell.click_through[-1] is False
    finally:
        app.shutdown()


def test_a_dark_screen_reaches_the_orb_and_so_does_its_return(qt):
    shell = FakeShell()
    app = make_app(picture=True, shell=shell)
    try:
        shell.dark = True
        app._watch_screen()
        assert app.orb._dark is True
        shell.dark = False
        app._watch_screen()
        assert app.orb._dark is False
    finally:
        app.shutdown()


def test_asking_for_the_field_keeps_it_open_even_when_the_keyboard_arrives_late(qt):
    app = make_app(picture=True)
    try:
        # The field is shown, but macOS has not handed over the keyboard yet.
        app.bar.focus_input = lambda: app.bar.reveal(True, animate=False)
        fold_now(app)
        assert not app.bar.revealed
        app.toggle_bar()
        app._refresh_state()                             # a look before the keyboard arrives
        assert app.bar.revealed
    finally:
        app.shutdown()


def test_the_orb_stops_showing_the_voice_when_the_microphone_goes_off(qt):
    app = voice_app(picture=True)
    try:
        app._voice_changed(True)
        app._on_level(-12.0)
        assert app.orb._level > 0.5
        app._voice_changed(False)
        assert app.orb._level == 0.0
        app._on_level(-12.0)                             # a last chunk from the microphone thread
        assert app.orb._level == 0.0
    finally:
        app.shutdown()


def test_the_orb_steps_aside_while_settings_is_open(qt, monkeypatch):
    import spelunking.app as app_module

    seen = {}

    class FakeDialog:
        quit_requested = False

        def __init__(self, config, judge=""):
            pass

        def exec(self):
            seen["opacity"] = app.orb.windowOpacity()
            seen["through"] = app.test_shell.orb_click_through[-1]
            return 0

    monkeypatch.setattr(app_module, "SettingsDialog", FakeDialog)
    app, typer, where = app_with_pointer(picture=True)
    try:
        where["pos"] = app.orb.ball().center().toPoint()
        assert pump(lambda: app.test_shell.orb_click_through[-1:] == [False])
        app._open_settings()
        assert seen == {"opacity": 0.0, "through": True}     # the dialog's lower rows are under it
        assert app.orb.windowOpacity() == 1.0
        assert pump(lambda: app.test_shell.orb_click_through[-1] is False)
    finally:
        app.shutdown()


def test_the_orb_takes_clicks_only_while_the_pointer_is_on_it(qt):
    app, typer, where = app_with_pointer(picture=True)
    try:
        through = app.test_shell.orb_click_through
        assert pump(lambda: through[-1:] == [True])          # the pointer is elsewhere: clicks go beneath
        where["pos"] = app.orb.ball().center().toPoint()
        assert pump(lambda: through[-1] is False)            # on the orb: it takes the click
        where["pos"] = app.orb.frameGeometry().topLeft() + QtCore.QPoint(6, 6)
        assert pump(lambda: through[-1] is True)             # a corner of its square is not the orb
        where["pos"] = app.orb.ball().center().toPoint()
        assert pump(lambda: through[-1] is False)
        submit(app, "go")
        assert pump(lambda: app.shown_state == "acting")
        assert through[-1] is True                           # while it works, everything goes beneath
    finally:
        app.stop()
        app.shutdown()


# -- moving the orb --------------------------------------------------------------

def test_the_field_follows_the_orb_while_it_is_dragged(qt):
    from spelunking.ui.orb_spot import bar_near_orb

    app = make_app(picture=True)
    try:
        available = app.qt.primaryScreen().availableGeometry()
        app.orb.move(available.x() + 40, available.y() + 300)
        app.orb.dragged.emit()
        assert app.bar.pos() == bar_near_orb(available, app.bar.size(), app.orb.frameGeometry())
    finally:
        app.shutdown()


def test_where_the_orb_is_dropped_is_remembered_for_next_time(qt):
    from spelunking.config import load
    from spelunking.ui.orb_spot import read_spots

    app = make_app(picture=True)
    try:
        available = app.qt.primaryScreen().availableGeometry()
        spot = QtCore.QPoint(available.x() + 40, available.y() + 30)
        app.orb.move(spot)
        app.orb.dropped.emit()
        saved = load()
        assert len(read_spots(saved.orb_spots)) == 1
    finally:
        app.shutdown()
    again = make_app(picture=True, config=saved)
    try:
        assert again.orb.pos() == spot
    finally:
        again.shutdown()


def test_put_the_orb_back_returns_it_home_and_forgets_the_spot(qt):
    from spelunking.config import load
    from spelunking.ui.bar import ORB_LIFT, bar_position
    from spelunking.ui.orb_spot import home_spot

    app = make_app(picture=True)
    try:
        available = app.qt.primaryScreen().availableGeometry()
        app.orb.move(available.x() + 40, available.y() + 30)
        app.orb.dropped.emit()
        app.put_orb_back()
        assert app.orb.pos() == home_spot(available)
        assert load().orb_spots == ""
        assert app.bar.pos() == bar_position(available, app.bar.size(), lift=ORB_LIFT)
    finally:
        app.shutdown()


def test_with_the_orb_at_the_top_a_caption_shows_below_it(qt):
    app = make_app(picture=True)
    try:
        available = app.qt.primaryScreen().availableGeometry()
        app.orb.move(available.x() + 300, available.y())
        app.orb.dropped.emit()
        fold_now(app)
        app.overlay.caption("Opening Safari")
        assert app.overlay.caption_rect().top() >= app.orb.y() + app.orb.height() - 30
    finally:
        app.shutdown()


# -- hold a key to talk ----------------------------------------------------------

class FakeMic:
    def __init__(self):
        self.calls = []
        self.running = False

    def start(self):
        self.running = True
        self.calls.append("start")

    def press(self):
        self.calls.append("press")

    def release(self):
        self.calls.append("release")

    def cancel(self):
        self.calls.append("cancel")

    def stop(self, wait=True):
        self.running = False
        self.calls.append("stop")


def test_holding_the_talk_key_listens_even_with_the_microphone_off(qt):
    app = make_app(picture=True)
    try:
        mic = FakeMic()
        app._make_mic = lambda: mic
        app.signals.talk.emit("down")
        assert mic.calls == ["start", "press"] and app.orb._awake
        app.signals.talk.emit("up")
        assert mic.calls == ["start", "press", "release", "stop"] and not app.orb._awake
        assert app._mic is None
    finally:
        app.shutdown()


def test_with_the_microphone_on_a_hold_leaves_it_on(qt):
    app = make_app()
    try:
        mic = FakeMic()
        app._make_mic = lambda: mic
        app._set_mic(True)
        app.signals.talk.emit("down")
        app.signals.talk.emit("cancel")
        assert mic.calls == ["start", "press", "cancel"] and app._mic is mic
    finally:
        app.shutdown()


def test_what_was_said_while_holding_goes_through_without_the_name(qt):
    app = voice_app()
    try:
        app.signals.heard.emit(Heard("open the report", app._clock() - 2.0, app._clock(), held=True))
        assert pump(lambda: sent(app) == ["open the report"])
        assert "voice: pass held" in voice_lines()
    finally:
        app.shutdown()


def test_the_talk_key_follows_the_setting(qt):
    app = make_app(config=Config(settle_scale=0.0, talk_key="off"))
    try:
        assert app.arbiter._talk_key is None
        app.apply_config(Config(settle_scale=0.0, talk_key="right_command"))
        assert app.arbiter._talk_key == "right_command"
    finally:
        app.shutdown()


# -- the conversation window -----------------------------------------------------

def test_after_a_command_the_next_one_needs_no_name(qt):
    app = voice_app(picture=True)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        assert app.orb._awake                              # the orb shows it is still listening
        clock.t += 15
        hear(app, "scroll down")
        assert pump(lambda: sent(app) == ["open the report", "scroll down"])
        assert any(line.startswith("voice: follow yes") for line in voice_lines())
    finally:
        app.shutdown()


def test_the_window_closes_after_its_seconds_of_quiet(qt):
    app = voice_app(picture=True)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        clock.t += 21
        app._refresh_state()
        assert not app.orb._awake
        hear(app, "scroll down")
        quiet(app)
        assert sent(app) == ["open the report"]
    finally:
        app.shutdown()


def test_the_window_waits_while_a_task_runs(qt):
    app = voice_app(script={"open the report": [("wait", {"seconds": 8})]}, sleep=asyncio.sleep)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: app.shown_state == "acting")
        clock.t += 60                                      # a long task: the window does not run down
        app._refresh_state()
        hear(app, "stop")
        assert pump(lambda: app.shown_state == "stopped")
        app._refresh_state()
        clock.t += 5
        hear(app, "close the report")
        assert pump(lambda: "close the report" in sent(app))
    finally:
        app.stop()
        app.shutdown()


def test_thats_all_closes_the_window(qt):
    app = voice_app()
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        hear(app, "That's all.")
        clock.t += 2
        hear(app, "scroll down")
        quiet(app)
        assert sent(app) == ["open the report"]
        assert "voice: close close" in voice_lines()
    finally:
        app.shutdown()


def test_with_keep_listening_off_every_command_takes_the_name(qt):
    app = voice_app(keep_listening_s=0)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        clock.t += 2
        hear(app, "scroll down")
        quiet(app)
        assert sent(app) == ["open the report"]
    finally:
        app.shutdown()


def test_the_names_seconds_ending_do_not_hide_an_open_window(qt):
    app = voice_app(picture=True)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: sent(app) == ["open the report"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        app._awake_look_off()                    # the timer for the name's eight seconds fires
        assert app.orb._awake
        app._voice_changed(False)                # switching the microphone off ends the window
        assert not app.orb._awake and app._follow_until == 0.0
    finally:
        app.shutdown()


# -- what changes while the judge is still thinking --

def held_at_the_judge(app, hold):
    app.judge = FakeJudge(True, hold)
    hear(app, "open the report")
    assert pump(lambda: len(app.judge.asked) == 1)


def test_switching_the_microphone_off_drops_what_is_still_with_the_judge(qt):
    hold = threading.Event()
    app = voice_app("smart")
    try:
        held_at_the_judge(app, hold)
        app._set_mic(False)
        hold.set()
        quiet(app)
        assert sent(app) == []
    finally:
        hold.set()
        app.shutdown()


def test_a_phrase_written_down_after_the_microphone_went_off_needs_the_name(qt):
    # The speech model is slow: the words can arrive after the switch.
    app = voice_app("smart")
    try:
        app.judge = FakeJudge(True)
        before = app._clock()
        app._set_mic(False)
        hear(app, "open the report", before - 1.0, before)
        quiet(app)
        assert sent(app) == [] and app.judge.asked == []
        hear(app, "Spelunking, open mail", before - 1.0, before)
        assert pump(lambda: sent(app) == ["open mail"])
    finally:
        app.shutdown()


@pytest.mark.parametrize("busy, settings", [((True, False), {}),
                                            ((False, True), {"voice_quiet_when_playing": True})])
def test_a_call_or_sound_that_starts_while_the_judge_thinks_wins(qt, busy, settings):
    hold = threading.Event()
    app = voice_app("smart", **settings)
    try:
        app.watch = FakeWatch(busy=(False, False))
        held_at_the_judge(app, hold)
        app.watch.busy = busy
        hold.set()
        quiet(app)
        assert sent(app) == []
    finally:
        hold.set()
        app.shutdown()


def test_the_second_look_asks_about_the_time_up_to_now(qt):
    hold, asked = threading.Event(), []
    app = voice_app("smart")
    try:
        app.watch = FakeWatch(busy=(False, False))
        app.watch.busy_between = lambda started, ended: asked.append((started, ended)) or (False, False)
        held_at_the_judge(app, hold)
        hold.set()
        assert pump(lambda: sent(app) == ["open the report"])
        assert len(asked) == 2 and asked[1][0] == asked[0][0] and asked[1][1] > asked[0][1]
    finally:
        hold.set()
        app.shutdown()


# -- the conversation window weighs what it hears --

def in_conversation(app, text="open the report"):
    """Say the name with a command, and wait until it is done and the window is open."""
    hear(app, f"Spelunking, {text}")
    assert pump(lambda: text in sent(app))
    assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
    app._refresh_state()


def test_room_talk_in_the_window_is_dropped_and_does_not_keep_it_open(qt):
    app = voice_app(picture=True)
    try:
        app._clock = clock = FakeClock()
        in_conversation(app)
        for talk in ("Yeah, I think so too.", "Did you get lunch yet?", "Put it on the counter."):
            clock.t += 6
            hear(app, talk)
            quiet(app, 0.1)
        assert sent(app) == ["open the report"]
        clock.t += 3                                       # 21 s since the command: the talk renewed nothing
        app._refresh_state()
        assert not app.orb._awake
        assert any(line.startswith("voice: follow no") for line in voice_lines())
    finally:
        app.shutdown()


def test_the_window_cannot_renew_itself_forever(qt):
    app = voice_app()
    try:
        app._clock = clock = FakeClock()
        in_conversation(app)
        taken = 1
        for _ in range(30):                                # a command every 10 s for five minutes
            clock.t += 10
            hear(app, "scroll down")
            quiet(app, 0.05)
            app._refresh_state()
        taken = len(sent(app))
        assert 15 <= taken <= 22                           # about three minutes, then it wants the name again
        in_conversation(app, "open mail")
        clock.t += 5
        hear(app, "scroll up")
        assert pump(lambda: sent(app)[-1] == "scroll up")
    finally:
        app.shutdown()


def test_one_short_answer_goes_through_when_it_asked_but_not_a_second(qt):
    asks = [("say", {"text": "Which account do you mean?"})]
    app = voice_app(script={"open the report": asks, "the work one": asks})
    try:
        app._clock = clock = FakeClock()
        in_conversation(app)
        clock.t += 3
        hear(app, "the work one")
        assert pump(lambda: sent(app) == ["open the report", "the work one"])
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        clock.t += 3
        hear(app, "sounds about right to me")              # it asked again, but nobody has called it since
        quiet(app)
        assert sent(app) == ["open the report", "the work one"]
    finally:
        app.shutdown()


def test_a_stop_while_a_follow_up_is_weighed_wins(qt):
    hold = threading.Event()
    app = voice_app()
    try:
        app._clock = clock = FakeClock()
        in_conversation(app)
        app.judge = FakeJudge(True, hold)
        clock.t += 2
        hear(app, "scroll down")
        assert pump(lambda: len(app.judge.asked) == 1) and app.judge.asked[0].following
        app.stop()
        hold.set()
        quiet(app)
        assert "scroll down" not in sent(app)
    finally:
        hold.set()
        app.shutdown()


def test_a_cancelled_hold_says_so_in_the_log(qt):
    app = voice_app()
    try:
        app._make_mic = lambda: FakeMic()
        app._talk("down")
        app._talk("cancel")
        assert voice_lines()[-2:] == ["voice: talk", "voice: talk cancelled"]
    finally:
        app.shutdown()


# -- small while it waits --

def test_the_orb_rests_small_and_grows_when_it_is_used(qt):
    app = voice_app(picture=True, orb_motion="still")
    try:
        clock = FakeClock()
        clock.t = time.monotonic()
        app._clock = app.orb._clock = clock
        assert app.orb.scale == 1.0                        # the field shows at the start, and the orb with it
        fold_now(app)
        clock.t += 5
        app.orb._resize()
        assert app.orb.scale < 0.5
        app.toggle_bar()                                   # the text field opens
        app._refresh_state()
        assert app.orb.scale == 1.0
        app.fold.dismiss()
        app.bar.input.clearFocus()
        app._refresh_state()
        clock.t += 5
        app.orb._resize()
        assert app.orb.scale < 0.5
        hear(app, "Spelunking.")                           # called: awake
        assert app.orb.scale == 1.0
    finally:
        app.shutdown()


def test_the_orb_keeps_its_size_when_the_setting_is_off(qt):
    app = make_app(picture=True, config=Config(orb_small_when_idle=False))
    try:
        fold_now(app)
        assert not pump(lambda: app.orb.scale != 1.0, timeout=2.5)
        app.config = dataclasses.replace(app.config, orb_small_when_idle=True)
        app._watch_screen()
        assert pump(lambda: app.orb.scale < 0.5, timeout=6)
    finally:
        app.shutdown()


def test_the_orbs_spot_is_kept_by_the_whole_screen_not_by_what_the_dock_leaves(qt):
    from spelunking.config import load
    from spelunking.ui.orb_spot import read_spots, screen_key

    app = make_app(picture=True)
    try:
        screen = app.qt.primaryScreen()
        name, full = screen.name(), screen.geometry()
        old = f"{screen_key(name, full).rsplit('x', 1)[0]}x{full.height() - 91}"
        app.config = dataclasses.replace(app.config, orb_spots=f"{old}=0.25,0.5")
        assert app._saved_orb_spot(screen.availableGeometry()) is not None
        app.orb.dropped.emit()
        assert list(read_spots(load().orb_spots)) == [screen_key(name, full)]
    finally:
        app.shutdown()


def test_time_spent_working_does_not_count_against_the_window(qt):
    app = voice_app(script={"open the report": [("wait", {"seconds": 1.0})]}, sleep=asyncio.sleep)
    try:
        app._clock = clock = FakeClock()
        hear(app, "Spelunking, open the report")
        assert pump(lambda: app.shown_state == "acting")
        app._refresh_state()
        clock.t += 400                                     # a long task
        app._refresh_state()
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        clock.t += 5
        hear(app, "scroll down")
        assert pump(lambda: sent(app)[-1] == "scroll down")
        assert pump(lambda: app.shown_state not in ("starting", "thinking", "acting"))
        app._refresh_state()
        clock.t += 200                                     # but a long silence after it does
        hear(app, "scroll down")
        quiet(app)
        assert sent(app).count("scroll down") == 1
    finally:
        app.shutdown()
