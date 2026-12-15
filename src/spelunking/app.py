"""Wires the bar, the overlay, the event tap, the microphone and the session
manager together.

Qt runs on the main thread. Sessions, Claude and the tools run on the agent
thread. The event tap and the microphone have threads of their own and reach
the interface only through Qt signals.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import __version__
from .agent_thread import AgentThread
from .arbiter import InputArbiter
from .brain import ScriptedBrain
from .config import Config, save
from .control import Controller, FakeController
from .demo import demo_steps
from .geometry import ScreenGeometry
from .keys import parse_combo
from .log import open_log
from .manager import BrainMaker, SessionManager, display_state
from .messages import WHERE_TO_GRANT, permissions_message
from .policy import SignInPolicy, required
from .screen import FakeScreen, Screen
from .ui.bar import CommandBar
from .ui.bridge import UiBridge
from .ui.overlay import Overlay
from .ui.settings import SettingsDialog
from .usage import TaskUsage, UsageMeter
from .voice.phrases import clean_transcript

FOCUS_SETTLE_MS = 150
STATE_POLL_MS = 150
FRONT_POLL_MS = 400
REAP_POLL_MS = 30_000
SESSION_IDLE_S = 300.0
WORKING_STATES = ("thinking", "acting")
QUIT_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
WORKING_OPACITY = 0.62
NO_TAP = (
    "Spelunking cannot watch your mouse and keyboard, so it will not act: it could not yield to you "
    f"or see Esc. Turn on Input Monitoring in {WHERE_TO_GRANT}, then start Spelunking again."
)


LOST_TAP = (
    "Spelunking lost sight of your mouse and keyboard, so it stopped the task. It could not have "
    "yielded to you or seen Esc."
)


class NullShell:
    """Platform glue that does nothing, for the demo away from a Mac and for tests."""

    def prepare(self) -> None:
        pass

    def style(self, bar, overlay) -> list[int]:
        return []

    def frontmost(self) -> tuple[int, str] | None:
        return None

    def activate(self, pid: int) -> bool:
        return False

    def activate_self(self) -> None:
        pass

    def set_click_through(self, bar, on: bool) -> None:
        pass

    def missing_permissions(self) -> list[str]:
        return []

    def request_permissions(self, names: list[str]) -> None:
        pass


class MacShell:
    """Window levels, focus and permissions through AppKit."""

    def __init__(self) -> None:
        from .mac import perms, windows

        self._perms = perms
        self._windows = windows

    def prepare(self) -> None:
        self._windows.hide_from_dock()

    def style(self, bar, overlay) -> list[int]:
        self._windows.style_overlay(overlay)
        self._windows.style_bar(bar)
        numbers = (self._windows.window_number(overlay), self._windows.window_number(bar))
        return [n for n in numbers if n]

    def frontmost(self) -> tuple[int, str] | None:
        front = self._windows.frontmost_app()
        if front is None or front[0] == os.getpid():
            return None
        return front

    def activate(self, pid: int) -> bool:
        return self._windows.activate(pid)

    def activate_self(self) -> None:
        self._windows.activate_self()

    def set_click_through(self, bar, on: bool) -> None:
        self._windows.set_click_through(bar, on)

    def missing_permissions(self) -> list[str]:
        return self._perms.missing()

    def request_permissions(self, names: list[str]) -> None:
        self._perms.request(names)


@dataclass
class Backends:
    controller: Controller
    screen: Screen
    make_brain: BrainMaker
    shell: object
    make_tap: Callable[[InputArbiter], object] | None
    # True when the real Mac is driven: permissions and a running tap are then required.
    live: bool = True
    # Window ids left out of screenshots. Filled in once the windows exist.
    exclude_ids: list[int] = field(default_factory=list)


def mac_backends(config: Config, log: Callable[[str], None], policy: SignInPolicy) -> Backends:
    policy = required(policy)
    from .mac.capture import QuartzScreen
    from .mac.input import QuartzController
    from .mac.tap import EventTap
    from .sdk_brain import AgentSdkBrain

    ids: list[int] = []

    def make_brain(cfg, runner, listener, prompt):
        return AgentSdkBrain(cfg, runner, listener, prompt, policy=policy, log=log)

    return Backends(
        QuartzController(),
        QuartzScreen(config, exclude_window_ids=lambda: ids),
        make_brain,
        MacShell(),
        lambda arbiter: EventTap(arbiter, log=log),
        live=True,
        exclude_ids=ids,
    )


def demo_backends(geometry: ScreenGeometry, log: Callable[[str], None]) -> Backends:
    def make_brain(cfg, runner, listener, prompt):
        return ScriptedBrain(runner, listener, lambda text: demo_steps(geometry))

    shell: object = NullShell()
    make_tap = None
    if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
        from .mac.tap import EventTap

        shell = MacShell()
        shell.missing_permissions = lambda: []  # the demo touches nothing, so it needs none
        # The hotkey and Esc twice work in the demo when watching input is already allowed.
        make_tap = lambda arbiter: EventTap(arbiter, log=log)  # noqa: E731
    return Backends(FakeController(), FakeScreen(geometry), make_brain, shell, make_tap, live=False)


class _Signals(QObject):
    """Arrivals from the tap and microphone threads, delivered on the main thread."""

    hotkey = Signal()
    kill = Signal()
    activity = Signal()
    heard = Signal(str)
    mic_error = Signal(str)


def _tray_icon() -> QIcon:
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(0, 0, 0), 4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawEllipse(QRectF(12, 18, 20, 20))
    painter.drawLine(QPointF(22, 18), QPointF(22, 6))
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    icon = QIcon(pixmap)
    icon.setIsMask(True)
    return icon


class SpelunkingApp:
    def __init__(
        self,
        config: Config,
        demo: bool = False,
        backends: Backends | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        policy: SignInPolicy | None = None,
    ) -> None:
        self.config = config
        self.demo = demo
        self.backends = backends
        # Needed only to build the live backends: the demo and a caller that
        # brings its own backends start no Claude session through this object.
        # A live start without one fails in `mac_backends`.
        self.policy = policy
        self._sleep = sleep or asyncio.sleep
        self.shown_state = "idle"
        self._brain_state = "idle"
        self._bar_focused = False
        self._click_through = False
        self._pointer_on_bar = False
        self._pointer_cleared = 0.0
        self._pointer = QCursor.pos
        self._clock = time.monotonic
        self._dispatched = False
        self._target: tuple[int, str] | None = None
        self._mic = None
        self._transcriber = None
        self._timers: list[QTimer] = []
        self._tray = None
        self.meter = UsageMeter()

    # -- life cycle -----------------------------------------------------------

    def _install_signals(self) -> None:
        """ctrl+C, a closed terminal window and `kill` all quit in order, so the
        session is closed and no mouse button or modifier key is left held down."""
        for sig in QUIT_SIGNALS:
            signal.signal(sig, lambda *_: self.qt.quit())

    def run(self) -> int:
        self.setup()
        self._install_signals()
        print(self._welcome())
        try:
            return int(self.qt.exec())
        finally:
            self.shutdown()

    def setup(self) -> None:
        self.qt = QApplication.instance() or QApplication(sys.argv[:1])
        self.qt.setApplicationName("Spelunking")
        self.qt.setQuitOnLastWindowClosed(False)
        self.log = open_log()
        self.log(f"spelunking {__version__} starting ({'demo' if self.demo else 'live'})")
        if self.backends is None:
            if self.demo:
                self.backends = demo_backends(self._qt_geometry(), self.log)
            else:
                self.backends = mac_backends(self.config, self.log, self.policy)
        backends = self.backends
        backends.shell.prepare()
        self.controller, self.screen = backends.controller, backends.screen
        self.signals = _Signals()
        self.bridge = UiBridge()
        self.bar = CommandBar(self.config)
        self.overlay = Overlay(self.screen.geometry(), text_color=self.config.caption_text_color,
                               background_color=self.config.caption_background_color)
        self.agent = AgentThread()
        self.agent.start()
        self.manager = SessionManager(
            self.config, backends.controller, backends.screen, self.bridge, self.bridge,
            backends.make_brain, log=self.log, sleep=self._sleep, on_busy=self._on_busy,
        )
        self.arbiter = InputArbiter(
            parse_combo(self.config.hotkey),
            on_user_activity=self._user_active_from_tap,
            on_kill=self._kill_from_tap,
            on_hotkey=self.signals.hotkey.emit,
            esc_window_s=self.config.esc_window_s,
        )
        self.tap = backends.make_tap(self.arbiter) if backends.make_tap else None
        self._connect()
        self._show_windows()
        self._start_timers()
        self._tray = self._build_tray()
        self._startup_checks()

    def shutdown(self) -> None:
        for timer in self._timers:
            timer.stop()
        self._stop_mic()
        if self.tap is not None:
            self.tap.stop()
        try:
            self.agent.submit(self.manager.close()).result(5)
        except Exception as exc:
            self.log(f"closing the session at shutdown failed: {exc}")
        self.agent.stop()
        if self._tray is not None:
            self._tray.hide()
        self.bar.close()
        self.overlay.close()
        self.log("spelunking stopped")

    def _welcome(self) -> str:
        if self.demo:
            return ("Spelunking demo. Type anything in the bar and press Return. Nothing on this Mac is "
                    "touched and no Claude usage is spent. Press ctrl+C here to quit.")
        lines = [f"Spelunking is running. Press {self.config.hotkey} to open the bar and Esc twice to stop "
                 "a task. Press ctrl+C here to quit."]
        notice = self.bar.notice_text.text()
        if notice:
            lines.append(notice)
        return "\n".join(lines)

    def _qt_geometry(self) -> ScreenGeometry:
        screen = self.qt.primaryScreen()
        size = screen.geometry()
        ratio = screen.devicePixelRatio()
        return ScreenGeometry.fit(
            size.width(), size.height(), int(size.width() * ratio), int(size.height() * ratio),
            self.config.screenshot_max_width, self.config.screenshot_max_pixels,
        )

    # -- wiring ---------------------------------------------------------------

    def _connect(self) -> None:
        bar, overlay, bridge, signals = self.bar, self.overlay, self.bridge, self.signals
        bar.submitted.connect(lambda text: self._dispatch(text, "typed"))
        bar.stop_clicked.connect(self.stop)
        bar.mic_toggled.connect(self._set_mic)
        bar.settings_clicked.connect(self._open_settings)
        bar.approved.connect(lambda: self._answer(True))
        bar.denied.connect(lambda: self._answer(False))
        bar.focus_changed.connect(self._on_focus)
        bar.dismissed.connect(self._return_focus)
        bar.resized.connect(self._place_caption)
        bridge.state.connect(self._on_brain_state)
        bridge.text.connect(lambda text: overlay.caption(text, "info"))
        bridge.tool.connect(bar.set_activity)
        bridge.done.connect(self._on_done)
        bridge.error.connect(self._on_error)
        bridge.limit.connect(bar.set_notice)
        bridge.usage.connect(self._on_usage)
        bridge.confirm.connect(self._on_confirm)
        bridge.confirm_done.connect(self._on_confirm_done)
        bridge.heard.connect(lambda text: overlay.caption(text, "heard"))
        bridge.caption_sig.connect(overlay.caption)
        bridge.annotate_sig.connect(overlay.annotate)
        bridge.clear_sig.connect(overlay.clear_annotations)
        bridge.cursor_sig.connect(overlay.cursor)
        bridge.style_sig.connect(self._on_style)
        bridge.level.connect(bar.set_level)
        signals.hotkey.connect(lambda: self.toggle_bar())
        signals.kill.connect(self.stop)
        signals.activity.connect(self._refresh_state)
        signals.heard.connect(lambda text: self._dispatch(text, "voice"))
        signals.mic_error.connect(self._on_mic_error)

    def _show_windows(self) -> None:
        self.overlay.show()
        self.bar.place(self.qt.primaryScreen().availableGeometry())
        self.bar.show()
        self.backends.exclude_ids[:] = self.backends.shell.style(self.bar, self.overlay)
        self._place_caption()

    def _timer(self, interval_ms: int, slot: Callable[[], None]) -> None:
        timer = QTimer()
        timer.setInterval(interval_ms)
        timer.timeout.connect(slot)
        timer.start()
        self._timers.append(timer)

    def _start_timers(self) -> None:
        self._timer(STATE_POLL_MS, self._refresh_state)
        self._timer(FRONT_POLL_MS, self._remember_front)
        self._timer(REAP_POLL_MS, lambda: self._run(self.manager.reap(SESSION_IDLE_S)))
        self._timer(250, lambda: None)  # lets Python notice ctrl+C while Qt runs

    def _build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(_tray_icon(), self.qt)
        menu = QMenu()
        menu.addAction("Open the bar").triggered.connect(lambda: self._open_bar())
        menu.addAction("Settings").triggered.connect(lambda: self._open_settings())
        menu.addSeparator()
        menu.addAction("Quit Spelunking").triggered.connect(lambda: self.qt.quit())
        tray.setContextMenu(menu)
        tray.setToolTip("Spelunking")
        tray.show()
        self._tray_menu = menu
        return tray

    def _startup_checks(self) -> None:
        backends = self.backends
        missing = backends.shell.missing_permissions() if backends.live else []
        if missing:
            # macOS shows its own prompts. Only the person at the Mac can answer them.
            backends.shell.request_permissions(missing)
            self.bar.set_notice(permissions_message(missing))
        watching = self._start_tap()
        if backends.live and not missing and not watching:
            # Accessibility normally covers this. When it does not, ask for the narrower permission.
            backends.shell.request_permissions(["Input Monitoring"])
            self.bar.set_notice(NO_TAP)
        if not watching:
            # Without the tap there is no hotkey, so open the bar now.
            QTimer.singleShot(250, lambda: None if self._dispatched else self._open_bar())
        if self.config.voice_on_start:
            QTimer.singleShot(400, lambda: self._set_mic(True))

    def _start_tap(self) -> bool:
        if self.tap is None:
            return False
        if getattr(self.tap, "available", False):
            return True
        try:
            return bool(self.tap.start())
        except Exception as exc:
            self.log(f"event tap failed to start: {type(exc).__name__}: {exc}")
            return False

    def _run(self, coro) -> None:
        """Run a coroutine on the agent thread and log it if it fails."""
        try:
            future = self.agent.submit(coro)
        except RuntimeError:
            return

        def done(result) -> None:
            if not result.cancelled() and result.exception() is not None:
                self.log(f"agent task failed: {result.exception()!r}")

        future.add_done_callback(done)

    # -- instructions ---------------------------------------------------------

    def _blocked(self) -> str:
        """Why Spelunking must not act right now. "" when it may."""
        backends = self.backends
        if not backends.live:
            return ""
        missing = backends.shell.missing_permissions()
        if missing:
            return permissions_message(missing)
        if not self._start_tap():
            return NO_TAP
        return ""

    def _dispatch(self, text: str, source: str) -> None:
        if source == "voice":
            # Coughs and key clicks come back from the speech model as noise tags.
            # They are not instructions and must not move the keyboard anywhere.
            text = clean_transcript(text)
        if not (text or "").strip():
            return
        self._dispatched = True
        reason = self._blocked()
        if reason:
            self.bar.set_notice(reason)
            self.overlay.caption(reason, "error")
            return
        self.bar.set_notice("")
        self._leave_bar()
        # A stop between now and the moment the instruction reaches Claude wins.
        stamp = self.manager.stop_count
        if self._bar_focused:
            # Hand the keyboard back to the app being worked in before Claude acts.
            self._return_focus()
            QTimer.singleShot(FOCUS_SETTLE_MS, lambda: self._run(self.manager.submit(text, source, stamp)))
        else:
            self._run(self.manager.submit(text, source, stamp))

    def _answer(self, approved: bool) -> None:
        self._leave_bar()
        self._return_focus()
        QTimer.singleShot(FOCUS_SETTLE_MS, lambda: self.agent.call(self.manager.answer, approved))

    def stop(self) -> None:
        """Stop the task now. Reached from the Stop button and from Esc twice."""
        self.manager.kill()
        self.overlay.clear_annotations()
        self._run(self.manager.stop())

    def _kill_from_tap(self) -> None:
        # On the tap thread: refuse further actions at once, then tidy up on the main thread.
        self.manager.kill()
        self.signals.kill.emit()

    def _user_active_from_tap(self) -> None:
        # On the tap thread: pause at once, then let the bar catch up without
        # waiting for its next poll, so a click on Stop does not fall through.
        self.manager.user_active()
        self.signals.activity.emit()

    def _on_busy(self, busy: bool) -> None:
        # On the agent thread. User input only counts as taking over while a task runs.
        self.arbiter.set_acting(busy)

    # -- focus ----------------------------------------------------------------

    def _remember_front(self) -> None:
        front = self.backends.shell.frontmost()
        if front is not None:
            self._target = front

    def _open_bar(self) -> None:
        self._remember_front()
        # The keyboard is about to move to the bar. Anything Spelunking is typing has
        # to stop first, or it would land in the bar and be read as an instruction.
        self.manager.user_active()
        self.backends.shell.activate_self()
        self.bar.focus_input()

    def toggle_bar(self) -> None:
        """The hotkey: open the bar for typing, or hand the keyboard back."""
        if self._bar_focused:
            self._return_focus()
            return
        self._open_bar()
        if not self._blocked():
            self._run(self.manager.ensure())  # warm up so the first instruction starts sooner

    def _return_focus(self) -> None:
        if self._target is not None:
            self.backends.shell.activate(self._target[0])
        self.bar.input.clearFocus()

    def _on_focus(self, focused: bool) -> None:
        # While the bar has the keyboard, Claude's keystrokes would land in it.
        self._bar_focused = focused
        if focused:
            self.manager.hold("bar")
        else:
            self.manager.release("bar")
        self._refresh_state()

    # -- what the interface shows ---------------------------------------------

    def _place_caption(self) -> None:
        self.overlay.set_caption_anchor(self.bar.y())

    def _on_brain_state(self, state: str) -> None:
        was_working = self.shown_state in ("thinking", "acting", "paused", "confirm")
        self._brain_state = state
        if state == "stopped" and was_working:
            # Esc twice with nothing running is just the user pressing Esc: say nothing.
            self.overlay.caption("Stopped.", "info")
        self._refresh_state()

    def _tap_watching(self) -> bool:
        tap = self.tap
        if tap is None:
            return False
        check = getattr(tap, "watching", None)
        if callable(check):
            return bool(check())
        return bool(getattr(tap, "available", False))

    def _watch_tap(self) -> None:
        """A task must not outlive the event tap. Without it there is no Esc
        twice, no yielding to the mouse, and the bar never takes a click on Stop."""
        if not self.backends.live or not self.manager.busy or self._tap_watching():
            return
        self.log("the event tap stopped during a task; stopping the task")
        self.stop()
        self.bar.set_notice(LOST_TAP)
        self.overlay.caption(LOST_TAP, "error")

    def _watch_pointer(self) -> None:
        """While the user's pointer rests on the bar, Spelunking waits and the bar takes clicks.

        The ordinary pause ends 1.5 s after the last movement, and the bar would
        go back to letting clicks through with the pointer sitting on Stop. Only
        the user's own mouse use during a task starts this, never Spelunking's.
        """
        over = self.bar.isVisible() and self.bar.frameGeometry().contains(self._pointer())
        if self._pointer_on_bar:
            if not over:
                self._leave_bar()
            return
        if not over:
            return
        touched = self.arbiter.last_pointer_touch
        if touched is None or touched <= self._pointer_cleared:
            return
        if self._clock() - touched < self.config.idle_resume_s:
            self._pointer_on_bar = True
            self.manager.hold("pointer")
            self.bar.set_pause_note("Paused while your pointer is on the bar.")

    def _leave_bar(self) -> None:
        """The user is done at the bar: they moved off it, sent an instruction or answered."""
        self._pointer_cleared = self._clock()
        if self._pointer_on_bar:
            self._pointer_on_bar = False
            self.manager.release("pointer")
            self.bar.set_pause_note("")

    def _refresh_state(self) -> None:
        self._watch_tap()
        self._watch_pointer()
        shown = display_state(self._brain_state, self.manager.paused, self.manager.confirming)
        if shown == self.shown_state:
            return
        self.shown_state = shown
        self.bar.set_state(shown)
        self.overlay.set_state(shown)
        # While Spelunking works, its clicks pass through the bar to whatever is beneath
        # it. Moving the mouse pauses the task, and the bar takes clicks again for
        # as long as the pointer stays on it.
        through = shown in WORKING_STATES
        if through != self._click_through:
            self._click_through = through
            self.backends.shell.set_click_through(self.bar, through)
            self.bar.setWindowOpacity(WORKING_OPACITY if through else 1.0)

    def _on_done(self, ok: bool, summary: str) -> None:
        if not ok and summary:
            self.overlay.caption(summary, "error")

    def _on_error(self, message: str) -> None:
        self.bar.set_notice(message)
        self.overlay.caption(message, "error")

    def _on_usage(self, usage: TaskUsage) -> None:
        self.meter.add(usage)
        self.log(self.meter.log_line())
        self._show_usage()

    def _show_usage(self) -> None:
        self.bar.set_usage(self.meter.text() if self.config.show_usage else "")

    def _on_confirm(self, summary: str) -> None:
        self.bar.show_confirm(summary)
        self._refresh_state()

    def _on_confirm_done(self) -> None:
        self.bar.hide_confirm()
        self._refresh_state()

    def _on_style(self, text_color, background_color) -> None:
        self.overlay.set_caption_style(text_color, background_color)
        self.config = dataclasses.replace(
            self.config,
            caption_text_color=text_color or self.config.caption_text_color,
            caption_background_color=background_color or self.config.caption_background_color,
        )
        save(self.config)

    # -- settings -------------------------------------------------------------

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.config)
        # The dialog takes the keyboard. Until it closes nothing is typed or clicked,
        # or Spelunking's own keystrokes could end up in its fields and be saved.
        self.manager.hold("settings")
        try:
            self.backends.shell.activate_self()
            accepted = dialog.exec()
        finally:
            self.manager.release("settings")
        if dialog.quit_requested:
            self.qt.quit()
        elif accepted:
            self.apply_config(dialog.result_config())

    def apply_config(self, config: Config) -> None:
        self.config = config
        self.bar.config = config
        save(config)
        self._show_usage()
        self.manager.set_config(config)
        self.arbiter.set_hotkey(parse_combo(config.hotkey))
        self.arbiter.esc_window_s = config.esc_window_s

    # -- microphone -----------------------------------------------------------

    def _set_mic(self, on: bool) -> None:
        if not on:
            self._stop_mic()
            self.bar.set_mic(False)
            return
        try:
            from .voice.mic import MicListener
            from .voice.stt import WhisperCppTranscriber, find_model

            if self._transcriber is None:
                model = find_model(self.config.whisper_model)
                if model is None:
                    raise RuntimeError("no whisper.cpp model was found in ~/.whisper-models")
                self._transcriber = WhisperCppTranscriber(model)
            self._mic = MicListener(self._transcriber, on_text=self.signals.heard.emit,
                                    on_level=self.bridge.on_level, on_error=self.signals.mic_error.emit)
            self._mic.start()
            self.bar.set_mic(True)
        except Exception as exc:
            self._mic = None
            self.bar.set_mic(False)
            self.bar.set_notice(f"Voice is unavailable: {exc}.")
            self.log(f"microphone could not start: {type(exc).__name__}: {exc}")

    def _stop_mic(self) -> None:
        mic, self._mic = self._mic, None
        if mic is not None:
            try:
                mic.stop()
            except Exception as exc:
                self.log(f"microphone could not stop: {exc}")

    def _on_mic_error(self, message: str) -> None:
        self.bar.set_notice(message)
