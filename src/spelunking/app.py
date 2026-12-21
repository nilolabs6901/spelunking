"""Wires the bar, the overlay, the event tap, the microphone and the session
manager together.

Qt runs on the main thread. Sessions, Claude and the tools run on the agent
thread. The event tap and the microphone have threads of their own and reach
the interface only through Qt signals.
"""

from __future__ import annotations

import asyncio
import dataclasses
import math
import os
import queue
import re
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import __version__
from .agent_thread import AgentThread
from .arbiter import InputArbiter
from .brain import ScriptedBrain
from .config import Config, home, save, spellings
from .control import Controller, FakeController
from .demo import demo_steps
from .geometry import ScreenGeometry
from .keys import parse_combo
from .log import open_log
from .mac.micuse import read_users
from .manager import BrainMaker, SessionManager, display_state
from .messages import WHERE_TO_GRANT, permissions_message
from .policy import SignInPolicy, required
from .screen import FakeScreen, Screen
from .ui.bar import MIC_TIP, CommandBar
from .ui.bridge import UiBridge
from .ui.fold import Fold
from .ui.orb import OrbWindow, effective_motion
from .ui.orb_spot import forget_spot, read_spots, saved_spot, screen_key, spot_from, spot_of, write_spots
from .ui.orb_texture import builtin_texture, load_texture
from .ui.overlay import Overlay
from .ui.settings import SettingsDialog
from .usage import TaskUsage, UsageMeter
from .voice.attention import AWAKE_S, FOLLOW_LIMIT_S, RECENT_S, Heard, Scene, Verdict, decide, is_instruction
from .voice.judge import Asked, Judge, installed_app_names, pick_judge
from .voice.micwatch import MicWatch
from .voice.phrases import clean_transcript, is_plain_no, is_stop_phrase

FOCUS_SETTLE_MS = 150
STATE_POLL_MS = 150
FRONT_POLL_MS = 400
REAP_POLL_MS = 30_000
SESSION_IDLE_S = 300.0
WORKING_STATES = ("thinking", "acting")
QUIT_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
WORKING_OPACITY = 0.62
ORB_POLL_MS = 1000
ORB_POINTER_MS = 60   # how often the pointer is checked against the orb, so a click on it is not missed
# The orb drawn by code is not approved yet. Until it is, the orb shows only for a
# picture of the user's own at ~/.spelunking/orb.png. True here is the whole switch.
BUILTIN_ORB_READY = False
# One ring leaves the orb for each of these: the actions that touch the Mac.
ORB_PULSE_TOOLS = ("click", "drag", "scroll", "type_text", "key")
ORB_NOTICE = "The picture at {path} cannot be the orb: {why}. Showing {instead} instead."
ORB_UNDRAWN = "The orb could not be drawn. Showing the bar instead."
JUDGE_WAIT_S = 1.2   # a judge slower than this is not waited for: the phrase is dropped
JUDGE_LINE = 4       # phrases that may wait behind the one the judge is on; more are dropped
TASK_STATES = ("starting", "thinking", "acting", "paused")
VOICE_HINT = 'Say "{name}, yes", or click Approve.'
VOICE_NOTE = 'Voice now waits for its name. Say "{name}, ..." first, or change this in Settings.'
MIC_HELD_TIP = "Another app has the microphone ({app}). Say the name first."
VOICE_LOG_RUN_S = 60.0   # the same voice line within this long is counted, not written again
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

    def style(self, bar, overlay, orb=None) -> list[int]:
        return []

    def reduce_motion(self) -> bool:
        return False

    def screen_dark(self) -> bool:
        return False

    def frontmost(self) -> tuple[int, str] | None:
        return None

    def activate(self, pid: int) -> bool:
        return False

    def activate_self(self) -> None:
        pass

    def set_click_through(self, window, on: bool) -> None:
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

    def style(self, bar, overlay, orb=None) -> list[int]:
        """Float the windows in their order: overlay, orb, bar. Their ids are left out of screenshots."""
        self._windows.style_overlay(overlay)
        windows = [overlay]
        if orb is not None:
            self._windows.style_orb(orb)
            windows.append(orb)
        self._windows.style_bar(bar)
        windows.append(bar)
        numbers = (self._windows.window_number(window) for window in windows)
        return [n for n in numbers if n]

    def reduce_motion(self) -> bool:
        return self._windows.reduce_motion()

    def screen_dark(self) -> bool:
        return self._windows.screen_dark()

    def frontmost(self) -> tuple[int, str] | None:
        front = self._windows.frontmost_app()
        if front is None or front[0] == os.getpid():
            return None
        return front

    def activate(self, pid: int) -> bool:
        return self._windows.activate(pid)

    def activate_self(self) -> None:
        self._windows.activate_self()

    def set_click_through(self, window, on: bool) -> None:
        self._windows.set_click_through(window, on)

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
    heard = Signal(object)  # a voice.attention.Heard
    talk = Signal(str)      # the talk key: "down", "up" or "cancel"
    judged = Signal(object)  # (ticket, the judge's answer, milliseconds it took)
    mic_error = Signal(str)


class _JudgeThread:
    """Asks the judge on one thread of its own, one phrase at a time.

    The answer goes back through `deliver`. Nothing waits for it: a phrase whose
    answer is late has been dropped by then, and shutting down does not wait
    for a judge that is still thinking.
    """

    def __init__(self, deliver: Callable[[tuple], None]) -> None:
        self._deliver = deliver
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._out = 0   # phrases asked and not answered yet
        self._lock = threading.Lock()

    def ask(self, judge: Judge, ticket: int, asked: Asked) -> bool:
        """False when enough are waiting already: a judge that is stuck must not gather a line."""
        with self._lock:
            if self._out > JUDGE_LINE:
                return False
            self._out += 1
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="spelunking-judge", daemon=True)
            self._thread.start()
        self._queue.put((judge, ticket, asked))
        return True

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            judge, ticket, asked = item
            started = time.perf_counter()
            try:
                answer = judge.is_request(asked)
            except Exception:
                answer = None
            took_ms = int((time.perf_counter() - started) * 1000)
            with self._lock:
                self._out -= 1
            try:
                self._deliver((ticket, answer, took_ms))
            except RuntimeError:
                return  # the app is gone

    def stop(self) -> None:
        self._queue.put(None)


def _code(kind: str) -> str:
    """The name of what went wrong, safe for the log: letters and digits only."""
    return re.sub(r"[^A-Za-z0-9_]", "", str(kind))[:60]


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
        self._orb_through = False
        self._orb_away = False   # out of the way of the settings window: unseen, and letting clicks through
        self._bar_opacity = 1.0
        self.orb: OrbWindow | None = None
        self._orb_motion = "still"
        self._orb_problem = ""
        # Read through the app each time, so a test can move the clock.
        self.fold = Fold(lambda: self._clock())
        self._pointer_on_bar = False
        self._pointer_cleared = 0.0
        self._pointer = QCursor.pos
        self._clock = time.monotonic
        self._dispatched = False
        self._target: tuple[int, str] | None = None
        self._mic = None
        self._transcriber = None
        self._voice_on = False
        self._holding = False        # the talk key is down
        self._talk_opened = False    # the microphone is on only for that
        self.judge: Judge | None = None
        self.watch: MicWatch | None = None
        self._awake_until = 0.0
        self._follow_until = 0.0   # the conversation window: open while a phrase starts before this
        self._called_at = float("-inf")   # when it was last called: by its name, or with the talk key
        self._working_from = 0.0   # when the window began to wait for a task
        self._may_answer = False   # called since the last unweighed answer, so one more may go through
        self._last_said = ""       # its own last caption, to know whether it asked something
        self._awake_timer: QTimer | None = None
        self._last_instruction: tuple[str, float] | None = None   # kept in memory only, never written down
        self._judge_started: float | None = None   # when a task began on the judge's say-so, until it acts
        # ticket: (the phrase, the stop count when it was heard, when it was begun, whether in the window)
        self._judging: dict[int, tuple[str, int, float, bool]] = {}
        self._mic_off_at = float("-inf")   # when the microphone was last switched off
        self._tickets = 0
        self._judge_thread: _JudgeThread | None = None
        self._voice_line = ""   # the last voice line written to the log, to count a run of it
        self._voice_line_at = 0.0
        self._voice_line_more = 0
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
        self.judge = pick_judge(home(), installed_app_names())
        self._judge_thread = _JudgeThread(self.signals.judged.emit)
        self.bridge = UiBridge()
        self.bar = CommandBar(self.config)
        self.overlay = Overlay(self.screen.geometry(), text_color=self.config.caption_text_color,
                               background_color=self.config.caption_background_color)
        self._build_orb()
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
            on_talk=self.signals.talk.emit,
            esc_window_s=self.config.esc_window_s,
        )
        self.arbiter.set_talk_key(self.config.talk_key)
        self.tap = backends.make_tap(self.arbiter) if backends.make_tap else None
        self._connect()
        self._show_windows()
        self._start_timers()
        self._tray = self._build_tray()
        self._startup_checks()
        if self._orb_problem and not self.bar.notice_text.text():
            self.bar.set_notice(self._orb_problem)

    def _build_orb(self) -> None:
        """The orb, when it is switched on and there is a picture for it: the user's
        own, or the built-in one once that is ready."""
        if not self.config.orb:
            return
        path = home() / "orb.png"
        texture, why = load_texture(path)
        if why:
            shown = str(path)
            user_home = str(Path.home())
            if shown.startswith(user_home):
                shown = "~" + shown[len(user_home):]
            instead = "the built-in orb" if BUILTIN_ORB_READY else "the bar"
            self._orb_problem = ORB_NOTICE.format(path=shown, why=why, instead=instead)
        if texture is None:
            if not BUILTIN_ORB_READY:
                return
            texture = builtin_texture()
        motion = effective_motion(self.config.orb_motion, self.backends.shell.reduce_motion())
        try:
            self.orb = OrbWindow(texture, motion, small_when_idle=self.config.orb_small_when_idle)
        except Exception as err:
            # A picture that loads can still be more than this Mac can draw. The bar is always there.
            self.log("orb stopped: " + _code(type(err).__name__))
            self._orb_problem = self._orb_problem or ORB_UNDRAWN
            return
        self._orb_motion = motion
        self.bar.set_glass(True)
        self.fold.nudge()  # the field shows at the start, so a new user sees where to type

    def _orb_failed(self, kind: str) -> None:
        """The orb could not be drawn. It goes, and the bar is shown as it always was."""
        orb, self.orb = self.orb, None
        if orb is None:
            return
        self.log("orb stopped: " + _code(kind))
        orb.stop()
        orb.close()
        self.bar.set_anchor(None)
        self.bar.reveal(True, animate=False)
        self._place_caption()
        self._apply_windows()

    def shutdown(self) -> None:
        for timer in self._timers:
            timer.stop()
        if self._awake_timer is not None:
            self._awake_timer.stop()
        self._stop_mic()
        self._stop_watch()
        self._judging.clear()
        self._end_voice_run()
        if self._judge_thread is not None:
            self._judge_thread.stop()   # not joined: a judge still thinking is left behind
        if self.orb is not None:
            self.orb.stop()
            self.orb.close()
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
        bar.dismissed.connect(self._on_dismissed)
        bar.resized.connect(self._place_caption)
        bar.shown_changed.connect(lambda shown: self._place_caption())
        bridge.state.connect(self._on_brain_state)
        bridge.text.connect(lambda text: overlay.caption(text, "info"))
        bridge.text.connect(self._said)
        bridge.tool.connect(bar.set_activity)
        bridge.tool.connect(self._on_tool)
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
        bridge.level.connect(self._on_level)
        signals.hotkey.connect(lambda: self.toggle_bar())
        signals.kill.connect(self.stop)
        signals.activity.connect(self._refresh_state)
        signals.heard.connect(self._hear)
        signals.judged.connect(self._on_judged)
        signals.talk.connect(self._talk)
        signals.mic_error.connect(self._on_mic_error)
        if self.orb is not None:
            self.orb.clicked.connect(lambda: self.toggle_bar())
            self.orb.failed.connect(self._orb_failed)
            self.orb.dragged.connect(self._follow_orb)
            self.orb.dropped.connect(self._remember_orb_spot)

    def _show_windows(self) -> None:
        self.overlay.show()
        available = self.qt.primaryScreen().availableGeometry()
        if self.orb is not None:
            self.orb.place(available, self._saved_orb_spot(available))
            self.bar.set_anchor(self.orb.frameGeometry())
            self.orb.show()
            self.orb.start()
        self.bar.place(available)
        self.bar.show()
        self.backends.exclude_ids[:] = self.backends.shell.style(self.bar, self.overlay, self.orb)
        self._place_caption()

    # -- moving the orb ----------------------------------------------------------

    def _saved_orb_spot(self, available):
        screen = self.qt.primaryScreen()
        share = saved_spot(read_spots(self.config.orb_spots), screen.name(), screen.geometry())
        return None if share is None else spot_from(share, available)

    def _follow_orb(self) -> None:
        """The field and the captions go where the orb is."""
        if self.orb is not None:
            self.bar.set_anchor(self.orb.frameGeometry())
            self._place_caption()

    def _store_orb_spot(self, share) -> None:
        screen = self.qt.primaryScreen()
        spots = forget_spot(read_spots(self.config.orb_spots), screen.name(), screen.geometry())
        if share is not None:
            spots[screen_key(screen.name(), screen.geometry())] = share
        self.config = dataclasses.replace(self.config, orb_spots=write_spots(spots))
        save(self.config)

    def _remember_orb_spot(self) -> None:
        """Dropped after a drag: it comes back here next time, on this screen."""
        if self.orb is None:
            return
        self._follow_orb()
        self._store_orb_spot(spot_of(self.orb.pos(), self.qt.primaryScreen().availableGeometry()))
        self.log("orb moved")

    def put_orb_back(self) -> None:
        """Back to the bottom centre, and the spot on this screen is forgotten."""
        if self.orb is None:
            return
        self.orb.place(self.qt.primaryScreen().availableGeometry())
        self._follow_orb()
        self._store_orb_spot(None)

    def _timer(self, interval_ms: int, slot: Callable[[], None]) -> None:
        timer = QTimer()
        timer.setInterval(interval_ms)
        timer.timeout.connect(slot)
        timer.start()
        self._timers.append(timer)

    def _start_timers(self) -> None:
        self._timer(STATE_POLL_MS, self._refresh_state)
        self._timer(FRONT_POLL_MS, self._remember_front)
        self._timer(ORB_POLL_MS, self._watch_screen)
        if self.orb is not None:
            self._timer(ORB_POINTER_MS, self._watch_orb)
        self._timer(REAP_POLL_MS, lambda: self._run(self.manager.reap(SESSION_IDLE_S)))
        self._timer(250, lambda: None)  # lets Python notice ctrl+C while Qt runs

    def _build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(_tray_icon(), self.qt)
        menu = QMenu()
        menu.addAction("Open the bar").triggered.connect(lambda: self._open_bar())
        menu.addAction("Settings").triggered.connect(lambda: self._open_settings())
        if self.orb is not None:
            menu.addAction("Put the orb back").triggered.connect(lambda: self.put_orb_back())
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

    def _dispatch(self, text: str, source: str, stamp: int | None = None) -> None:
        """Send an instruction on. `stamp` is the stop count from when it was given;
        without one it is taken now."""
        if source == "voice":
            # Coughs and key clicks come back from the speech model as noise tags.
            # They are not instructions and must not move the keyboard anywhere.
            text = clean_transcript(text)
        if not (text or "").strip():
            return
        self._dispatched = True
        self._last_said = ""   # what it asked before is answered or passed over
        reason = self._blocked()
        if reason:
            self.bar.set_notice(reason)
            self.overlay.caption(reason, "error")
            return
        self.bar.set_notice("")
        self._leave_bar()
        # A stop between now and the moment the instruction reaches Claude wins.
        if stamp is None:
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
        self._close_follow()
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

    # -- speech ---------------------------------------------------------------

    def _scene(self, heard: Heard | None = None, since: float | None = None, following: bool = False) -> Scene:
        """What is true right now, for the rules that weigh a phrase. `since` is when a
        phrase weighed a second time was begun: a call that started after it counts too.
        `following` says that phrase was heard in the conversation window, and counts only
        while the window has not been closed."""
        config = self.config
        on_mic = playing = False
        spoken = None if since is None else (since, self._clock())
        if heard is not None:
            spoken = (heard.started, heard.ended)
        if spoken is not None and self.watch is not None and config.voice_addressing != "all":
            capturing, sounding = self.watch.busy_between(*spoken)
            on_mic = capturing and config.voice_quiet_on_calls
            playing = sounding and config.voice_quiet_when_playing
        started = self._judge_started
        return Scene(
            mode=config.voice_addressing,
            task_running=self.shown_state in TASK_STATES,
            question=self.manager.confirming,
            # By when the phrase was begun, not by when its words arrived: a long
            # sentence said in time still counts. One weighed again later never does.
            awake=heard is not None and heard.started < self._awake_until,
            others_on_mic=on_mic,
            others_playing=playing,
            judge_start_age=None if started is None else self._clock() - started,
            held=heard is not None and heard.held,
            following=(following and self._follow_until > 0 if heard is None else
                       config.keep_listening_s > 0 and heard.started < self._follow_until),
            answering=heard is not None and self._may_answer and self._last_said.rstrip().endswith("?"),
        )

    def _hear(self, heard: Heard) -> None:
        """A phrase from the microphone. Most speech in a room is not for Spelunking:
        the rules decide, and what they drop is neither shown nor written down."""
        stamp = self.manager.stop_count   # a stop from here on wins over this phrase
        scene = self._scene(heard)
        verdict = decide(heard.text, scene, self.config.voice_name, spellings(self.config))
        if verdict.action == "judge":
            if heard.started < self._mic_off_at:
                # Its words arrived after the microphone was switched off.
                self._log_voice("voice: drop mic_off")
                return
            self._ask_judge(verdict.text, scene.task_running, stamp, heard.started, verdict.reason == "follow")
            return
        self._log_voice(f"voice: {verdict.action} {verdict.reason}")
        self._apply(verdict, stamp, heard.ended)

    def _log_voice(self, line: str) -> None:
        """One line per thing the rules did with speech: an action and a reason code,
        never a word that was said. A room full of talk repeats the same line all
        day, so a run of one line is written once and then counted."""
        now = self._clock()
        if line == self._voice_line and now - self._voice_line_at < VOICE_LOG_RUN_S:
            self._voice_line_more += 1
            return
        self._end_voice_run()
        self._voice_line, self._voice_line_at = line, now
        self.log(line)

    def _end_voice_run(self) -> None:
        if self._voice_line_more:
            self.log(f"{self._voice_line}, {self._voice_line_more} more")
        self._voice_line, self._voice_line_more = "", 0

    def _apply(self, verdict: Verdict, stamp: int, ended: float | None = None) -> None:
        """Carry out what the rules decided. `ended` is when the phrase stopped being spoken."""
        text = verdict.text
        if verdict.action == "stop" or (verdict.action == "pass" and (is_stop_phrase(text) or is_plain_no(text))):
            self._drop_waiting()
        if verdict.action == "pass":
            self._set_awake(False)
            if verdict.reason in ("name", "awake", "all", "held", "answer"):
                self._took(text)
            if verdict.reason in ("name", "awake", "held"):
                self._called_at = self._working_from = self._clock()
                self._may_answer = True
                self._open_follow()
            elif verdict.reason == "answer":
                self._may_answer = False   # one per call: its question must not turn a room into a conversation
                self._open_follow()
            self._dispatch(text, "voice", stamp)
        elif verdict.action == "close":
            self._close_follow()
        elif verdict.action == "wake":
            self._set_awake(True, self._clock() if ended is None else ended)
        elif verdict.action == "stop":
            self.stop()

    # -- the conversation window ----------------------------------------------------

    def _open_follow(self) -> None:
        """A command was taken: for a while the next one needs no name. What is said without
        the name renews the window too, but not for longer than FOLLOW_LIMIT_S after a call."""
        seconds = self.config.keep_listening_s
        if seconds > 0 and self._clock() - self._called_at < FOLLOW_LIMIT_S:
            if self.shown_state in TASK_STATES:
                self._hold_follow()
            else:
                self._follow_until = self._clock() + seconds
        self._update_listening_look()

    def _hold_follow(self) -> None:
        """A task runs: the window waits for its end, however long that takes."""
        if self._follow_until != math.inf:
            self._follow_until, self._working_from = math.inf, self._clock()

    def _close_follow(self) -> None:
        self._follow_until = 0.0
        self._may_answer = False
        self._update_listening_look()

    def _said(self, text: str) -> None:
        self._last_said = text

    def _update_listening_look(self) -> None:
        """The orb looks awake while the name's seconds, the conversation window or a hold is open."""
        if self.orb is None:
            return
        now = self._clock()
        self.orb.set_awake(self._awake_until > now or self._follow_until > now or self._holding)

    def _drop_waiting(self) -> None:
        """A stop or a no also ends whatever was said before it and is still with the judge."""
        if self._judging:
            self._judging.clear()
            self._log_voice("voice: drop stopped")

    def _took(self, text: str) -> None:
        """Speech was taken as meant for Spelunking: show it, and remember an instruction."""
        if self.orb is not None:
            self.orb.flare()
        if is_instruction(text):
            self._last_instruction = (text, self._clock())

    def _set_awake(self, on: bool, since: float = 0.0) -> None:
        """Open or close the window after the name was said on its own.

        It runs from the end of the name (`since`) to the start of the next
        phrase, on the microphone's own times, so a long sentence begun in time
        counts however long the speech model takes over it.
        """
        self._awake_until = since + AWAKE_S if on else 0.0
        self._update_listening_look()
        if on and self._awake_timer is None:
            # Phrase times decide what is in time. The timer only puts the orb's look back.
            self._awake_timer = QTimer()
            self._awake_timer.setSingleShot(True)
            self._awake_timer.timeout.connect(self._awake_look_off)
        if on:
            self._awake_timer.start(max(0, int((self._awake_until - self._clock()) * 1000)))
        elif self._awake_timer is not None:
            self._awake_timer.stop()

    def _awake_look_off(self) -> None:
        self._update_listening_look()

    def _ask_judge(self, text: str, task_running: bool, stamp: int, started: float, following: bool) -> None:
        """Nobody said the name and no rule settles it: ask the judge, and do not wait long."""
        last = self._last_instruction
        earlier = last[0] if last is not None and self._clock() - last[1] < RECENT_S else ""
        self._tickets += 1
        ticket = self._tickets
        if not self._judge_thread.ask(self.judge, ticket, Asked(text, task_running, earlier, following)):
            self._log_voice("voice: judge busy")
            return
        self._judging[ticket] = (text, stamp, started, following)
        QTimer.singleShot(int(JUDGE_WAIT_S * 1000), lambda: self._judge_late(ticket))

    def _judge_late(self, ticket: int) -> None:
        if self._judging.pop(ticket, None) is not None:
            self._log_voice("voice: judge slow")

    def _on_judged(self, result: tuple) -> None:
        ticket, answer, took_ms = result
        waiting = self._judging.pop(ticket, None)
        if waiting is None:
            return   # too late: it was dropped when its time ran out
        text, stamp, started, following = waiting
        kind = "follow" if following else "judge"
        if answer is not True:
            self._log_voice(f"voice: {kind} no {took_ms}ms")
            return
        self._log_voice(f"voice: {kind} yes {took_ms}ms")
        # Things may have changed while the judge thought: a question appeared, a
        # call started, a stop was pressed. The rules look once more.
        verdict = decide(text, self._scene(since=started, following=following), self.config.voice_name,
                         spellings(self.config))
        if verdict.action == "judge":
            # A yes for the window is a looser yes. With the window closed since, it is worth nothing.
            if self.manager.stop_count != stamp or (following and verdict.reason != "follow"):
                self._log_voice("voice: drop stopped")
                return
            self._took(text)
            if following:
                self._open_follow()
            self._judge_started = self._clock()
            self._dispatch(text, "voice", stamp)
        else:
            self._log_voice(f"voice: {verdict.action} {verdict.reason}")
            if verdict.action in ("pass", "stop"):
                self._apply(verdict, stamp)

    def _voice_changed(self, mic_on: bool) -> None:
        """The microphone went on or off, or the settings changed: the hint in a question,
        the one-time note, the watch for other apps, and the orb's microphone mark."""
        self._voice_on = bool(mic_on)
        config = self.config
        name = config.voice_name.capitalize()
        by_name = self._voice_on and config.voice_addressing != "all"
        self.bar.set_voice_hint(VOICE_HINT.format(name=name) if by_name else "")
        if self._voice_on and config.voice_addressing == "name" and not config.voice_note_seen:
            self.config = dataclasses.replace(config, voice_note_seen=True)
            self.bar.config = self.config
            save(self.config)
            self.bar.set_notice(VOICE_NOTE.format(name=name))
        wanted = by_name and (config.voice_quiet_on_calls or config.voice_quiet_when_playing)
        if wanted and self.watch is None:
            self.watch = MicWatch(read_users, os.getpid())
            self.watch.start()
        elif not wanted:
            self._stop_watch()
        if not self._voice_on:
            self._set_awake(False)
            self._close_follow()
            if self.orb is not None:
                self.orb.set_level(-120.0)   # the last level it was told would keep the rings going
        self._show_mic_holder()

    def _stop_watch(self) -> None:
        watch, self.watch = self.watch, None
        if watch is not None:
            watch.stop()

    def _show_mic_holder(self) -> None:
        """A pause mark on the microphone while another app is using it."""
        holder = ""
        if self._voice_on and self.watch is not None and self.config.voice_quiet_on_calls:
            holder = self.watch.holder()
        self.bar.set_mic_yielding(bool(holder), MIC_HELD_TIP.format(app=holder) if holder else MIC_TIP)
        if self.orb is not None:
            self.orb.set_mic(self._voice_on, yielding=bool(holder))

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
        self.fold.nudge()   # asked for: it stays, even if the keyboard arrives after the next look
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

    def _on_dismissed(self) -> None:
        """Esc in an empty field: hand the keyboard back and fold the field away at once."""
        self._return_focus()
        self.fold.dismiss()
        self._refresh_state()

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
        """Captions sit above whichever is topmost: the text field when it shows, else the orb."""
        if self.orb is None:
            self.overlay.set_caption_anchor(self.bar.y())
            return
        # Above whatever shows; below it when the orb has been put at the top of the screen.
        shown = [self.orb.frameGeometry()] + ([self.bar.frameGeometry()] if self.bar.revealed else [])
        top = min(r.top() for r in shown)
        bottom = max(r.bottom() for r in shown)
        self.overlay.set_caption_anchor(top, below=bottom)

    def _on_tool(self, tool: str) -> None:
        if tool in ORB_PULSE_TOOLS:
            self._judge_started = None   # it has acted: a plain no is no longer a stop
            if self.orb is not None:
                self.orb.pulse()

    def _on_level(self, db: float) -> None:
        # A last chunk can arrive after the microphone went off.
        if self.orb is not None and (self._voice_on or self._holding):
            self.orb.set_level(db)

    def _watch_screen(self) -> None:
        """Once a second: who else has the microphone, no frames for a display
        nobody can see, and less motion when macOS asks for it."""
        self._show_mic_holder()
        if self.orb is None:
            return
        shell = self.backends.shell
        self.orb.set_dark(shell.screen_dark())
        self._orb_motion = effective_motion(self.config.orb_motion, shell.reduce_motion())
        self.orb.set_motion(self._orb_motion)
        self.orb.set_small_when_idle(self.config.orb_small_when_idle)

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
        over = self.bar.isVisible() and self.bar.revealed and self.bar.frameGeometry().contains(self._pointer())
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
        if self._follow_until > 0:
            # The window waits while a task runs, and counts its seconds from when it ends.
            if shown in TASK_STATES:
                self._hold_follow()
            elif self._follow_until == math.inf:
                self._called_at += self._clock() - self._working_from   # working is not talking
                in_time = self._clock() - self._called_at < FOLLOW_LIMIT_S
                self._follow_until = self._clock() + self.config.keep_listening_s if in_time else 0.0
            self._update_listening_look()
        if shown != self.shown_state:
            in_task = TASK_STATES + ("confirm",)
            if self.shown_state in in_task and shown not in in_task:
                self._judge_started = None   # the task is over
            self.shown_state = shown
            self.bar.set_state(shown)
            self.overlay.set_state(shown)
            if self.orb is not None:
                self.orb.set_state(shown)
        self._apply_windows()

    def _apply_windows(self) -> None:
        """Which windows show, and which let clicks through.

        While Spelunking works, its clicks pass through the bar and the orb to
        whatever is beneath them. Moving the mouse pauses the task, and the bar
        takes clicks again for as long as the pointer stays on it. With the
        orb on screen the bar is also folded away when nobody needs it: fully
        see-through, and letting clicks through like that.
        """
        working = self.shown_state in WORKING_STATES
        shell = self.backends.shell
        revealed = True
        if self.orb is not None:
            revealed = self.fold.wanted(
                focused=self._bar_focused, has_text=bool(self.bar.input.text()),
                state=self.shown_state, notice=not self.bar.notice.isHidden(),
            )
            self.bar.reveal(revealed, animate=self._orb_motion != "still")
            self.orb.set_open(revealed)
            self._watch_orb()
        through = working or not revealed
        if through != self._click_through:
            self._click_through = through
            shell.set_click_through(self.bar, through)
        opacity = WORKING_OPACITY if working else 1.0
        if opacity != self._bar_opacity:
            self._bar_opacity = opacity
            self.bar.set_base_opacity(opacity)

    def _watch_orb(self) -> None:
        """The orb takes a click only where it looks like something to click.

        Its window is a square. A window that takes clicks takes them everywhere
        in its frame, so it lets them through unless the pointer is on the ball.
        While Spelunking works, and while the orb is put away, it lets them
        through there too.
        """
        if self.orb is None:
            return
        through = (self.shown_state in WORKING_STATES or self._orb_away
                   or not self.orb.covers(self._pointer()))
        if through != self._orb_through:
            self._orb_through = through
            self.backends.shell.set_click_through(self.orb, through)

    def _put_orb_away(self, away: bool) -> None:
        """Out of the way of a window that sits beneath it. Not hidden: it keeps its
        place among the windows that are left out of screenshots."""
        self._orb_away = away
        if self.orb is not None:
            self.orb.setWindowOpacity(0.0 if away else 1.0)
            self._watch_orb()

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
        # The name said before a question was not said about it: what is overheard next must not answer.
        self._set_awake(False)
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
        dialog = SettingsDialog(self.config, judge=self.judge.name)
        # The dialog takes the keyboard. Until it closes nothing is typed or clicked,
        # or Spelunking's own keystrokes could end up in its fields and be saved.
        self.manager.hold("settings")
        self._put_orb_away(True)   # the orb floats above every window, and the dialog's lower rows are under it
        try:
            self.backends.shell.activate_self()
            accepted = dialog.exec()
        finally:
            self._put_orb_away(False)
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
        self.arbiter.set_talk_key(config.talk_key)
        self.arbiter.esc_window_s = config.esc_window_s
        self._voice_changed(self._voice_on)
        self._watch_screen()  # the motion setting applies at once; the orb itself at the next start

    # -- microphone -----------------------------------------------------------

    def _set_mic(self, on: bool) -> None:
        if not on:
            self._stop_mic()
            # Nobody said the name in what is still with the judge, so it goes with the microphone.
            self._mic_off_at = self._clock()
            self._judging.clear()
            self.bar.set_mic(False)
            self._voice_changed(False)
            return
        try:
            if self._mic is None:
                self._mic = self._make_mic()
            if not self._mic.running:
                self._mic.start()
            self._talk_opened = False   # switched on: it stays on after a hold ends
            self.bar.set_mic(True)
            self._voice_changed(True)
        except Exception as exc:
            self._mic = None
            self.bar.set_mic(False)
            self._voice_changed(False)
            self.bar.set_notice(f"Voice is unavailable: {exc}.")
            self.log(f"microphone could not start: {type(exc).__name__}: {exc}")

    def _make_mic(self):
        from .voice.mic import MicListener
        from .voice.stt import WhisperCppTranscriber, find_model

        if self._transcriber is None:
            model = find_model(self.config.whisper_model)
            if model is None:
                raise RuntimeError("no whisper.cpp model was found in ~/.whisper-models")
            self._transcriber = WhisperCppTranscriber(model)
        return MicListener(self._transcriber, on_heard=self.signals.heard.emit,
                           on_level=self.bridge.on_level, on_error=self.signals.mic_error.emit)

    def _talk(self, state: str) -> None:
        """The talk key went down, came up, or turned out to be part of a shortcut."""
        if state == "down":
            if self._holding:
                return
            try:
                if self._mic is None:
                    self._mic = self._make_mic()
                    self._talk_opened = True
                if not self._mic.running:
                    self._mic.start()
            except Exception as exc:
                self._mic = None
                self.bar.set_notice(f"Voice is unavailable: {exc}.")
                self.log(f"microphone could not start: {type(exc).__name__}: {exc}")
                return
            self._holding = True
            self._mic.press()
            self._update_listening_look()
            self._log_voice("voice: talk")
            return
        if not self._holding:
            return
        self._holding = False
        mic = self._mic
        if mic is not None:
            mic.release() if state == "up" else mic.cancel()
            if state != "up":
                self._log_voice("voice: talk cancelled")   # another key was pressed: it was a shortcut
            if self._talk_opened:
                # Opened for this hold only: close it, without waiting for the words.
                self._mic, self._talk_opened = None, False
                mic.stop(wait=False)
        self._update_listening_look()
        if self.orb is not None and not self._voice_on:
            self.orb.set_level(-120.0)

    def _stop_mic(self) -> None:
        mic, self._mic = self._mic, None
        if mic is not None:
            try:
                mic.stop()
            except Exception as exc:
                self.log(f"microphone could not stop: {exc}")

    def _on_mic_error(self, message: str) -> None:
        self.bar.set_notice(message)
