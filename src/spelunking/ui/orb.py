"""The orb: a small window that shows the state as motion and colour.

Frames are drawn by `OrbRenderer` on a thread of their own. The window paints
the newest frame and never waits for one. A click on the orb is reported; what
it does is the app's business.

While nobody needs it the ball rests small, and it grows to its full size when
it is in use. The window keeps one size through that; only the picture in it
changes. The small ball sits as far into the window as the window sits into
the screen, so in a corner it rests in that corner and grows out of it.
"""

from __future__ import annotations

import dataclasses
import math
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from . import theme
from .bar import paint_microphone
from .orb_render import FRAME, Look, OrbRenderer

ORB_BOX = 184
DISC_RADIUS = 57            # the sphere itself; the glow reaches the edge of the box
CLICK_RADIUS = DISC_RADIUS + 8   # the ball and a finger's width of its glow: what looks like something to click
MIN_CLICK_RADIUS = 22       # however small the ball is, it stays easy to hit
REST_SCALE = 0.42           # the size at rest, as a share of the full size
REST_FRAME = 96             # pixels a side of a frame at rest: a quarter of the work of a full one
GROW_S, SHRINK_S = 0.40, 0.50
LINGER_S = 1.5              # it stays full size this long after use, so a gap between two steps does not show
SPRING = 1.2                # how far it swings past its full size: about 3 parts in 100
_STEP_MS = 16
FLARE_S = 0.6
ERROR_FLICKER_S = 0.8
MARK_OFFSET = 44            # the microphone mark sits this far right of and below the middle
MARK_SIZE = 22
MIN_MARK = 0.65             # on the small ball the mark shrinks less than the ball, or nobody could read it
_MARK_BACK = QColor(8, 14, 26, 220)
_RATES = {"full": (30.0, 20.0), "calm": (12.0, 12.0)}   # at work, idle


def _tint(color: QColor) -> tuple[float, float, float]:
    return (color.redF(), color.greenF(), color.blueF())


LOOKS: dict[str, Look] = {
    "idle": Look(),
    "starting": Look(energy=1.8, gain=1.05, halo=1.1),
    "thinking": Look(energy=2.6, gain=1.10, halo=1.2),
    "acting": Look(energy=1.9, gain=1.12, halo=1.15),
    "confirm": Look(energy=0.8, gain=1.0, halo=1.25, tint=_tint(theme.PURPLE), tint_amount=1.0),
    "paused": Look(energy=0.3, gain=0.92, halo=0.85, tint=_tint(theme.AMBER), tint_amount=1.0),
    "error": Look(energy=1.3, gain=1.0, halo=1.1, tint=_tint(theme.RED), tint_amount=1.0),
    "awake": Look(energy=1.9, gain=1.28, halo=1.7),
}


def look_for(state: str) -> Look:
    """The look of a state. A state the orb does not know is drawn as idle."""
    return LOOKS.get(state, LOOKS["idle"])


def effective_motion(setting: str, reduce_motion: bool) -> str:
    """The motion to use: the setting, or still when macOS asks for less motion."""
    return "still" if reduce_motion or setting not in _RATES else setting


def _spring(t: float) -> float:
    """0 to 1, a little past 1 on the way, and back."""
    return 1.0 + (SPRING + 1.0) * (t - 1.0) ** 3 + SPRING * (t - 1.0) ** 2


def _ease_out(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _ease(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _to_image(frame: np.ndarray) -> QImage:
    height, width = frame.shape[:2]
    image = QImage(frame.data, width, height, 4 * width, QImage.Format.Format_RGBA8888_Premultiplied)
    return image.copy()  # the copy owns its pixels; the array may go


class OrbWindow(QWidget):
    clicked = Signal()
    dragged = Signal()          # moved by hand, while the button is still down
    dropped = Signal()          # let go after a drag: the new place is worth keeping
    failed = Signal(str)        # the class name of what went wrong, nothing else
    _frame_ready = Signal()

    def __init__(self, texture: np.ndarray, motion: str = "full", parent: QWidget | None = None,
                 small_when_idle: bool = False) -> None:
        super().__init__(parent)
        flags = (
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if sys.platform != "darwin":
            flags |= Qt.WindowType.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(ORB_BOX, ORB_BOX)
        self.state = "idle"
        self.frames = 0
        self._renderer = OrbRenderer(texture, FRAME, small=REST_FRAME)
        self._motion = effective_motion(motion, False)
        self._clock = time.monotonic
        self._level = 0.0
        self._awake = False
        self._flare_until = 0.0
        self._error_since: float | None = None
        self._mic = False
        self._yielding = False
        self._dark = False
        self._image: QImage | None = None
        self._pending: np.ndarray | None = None
        self._waiting = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = False
        self._frame_ready.connect(self._take_frame)

        self._bounds: QRect | None = None          # the usable screen it was placed on
        self._press: tuple[QPoint, QPointF] | None = None   # where, and from the ball's middle at full size
        self._pointer = QPoint()
        self._dragging = False
        self._open = False                         # the text field shows
        self._small_when_idle = bool(small_when_idle)
        self.scale = REST_SCALE if small_when_idle else 1.0
        self._goal = self.scale
        self._change: tuple[float, float] = (self.scale, 0.0)   # the size a change began at, and when
        self._unused_since: float | None = None
        self._resting = self.scale == REST_SCALE   # read by the frame thread, which then draws small frames
        self._resizer = QTimer(self)
        self._resizer.setSingleShot(True)
        self._resizer.setTimerType(Qt.TimerType.PreciseTimer)
        self._resizer.timeout.connect(self._resize)
        self._fit_mask()

    # -- what the app sets ----------------------------------------------------

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self._error_since = self._clock() if state == "error" else None
        self.state = state
        self._resize()
        self._changed()

    def set_level(self, db: float) -> None:
        """The microphone's level in dB, on the scale the bar's button uses."""
        self._level = max(0.0, min(1.0, (db + 50.0) / 40.0))

    def pulse(self) -> None:
        """An action happened: one ring leaves the rim."""
        self._renderer.pulse()

    def flare(self) -> None:
        """It took what was said: a short burst of the awake look, and a ring."""
        self._flare_until = self._clock() + FLARE_S
        self._renderer.pulse()
        self._resize()

    def set_awake(self, on: bool) -> None:
        """Hold the awake look while it waits for the sentence after its name."""
        if on != self._awake:
            self._awake = on
            self._resize()
            self._changed()

    def set_open(self, on: bool) -> None:
        """The text field shows, so the orb is in use."""
        if on != self._open:
            self._open = on
            self._resize()

    def set_small_when_idle(self, on: bool) -> None:
        if on != self._small_when_idle:
            self._small_when_idle = bool(on)
            self._resize()

    def set_mic(self, on: bool, yielding: bool = False) -> None:
        """Show the microphone mark while listening, with a pause mark while it yields."""
        if (on, yielding) != (self._mic, self._yielding):
            self._mic, self._yielding = on, yielding
            self.update()

    def set_motion(self, motion: str) -> None:
        motion = effective_motion(motion, False)
        if motion == self._motion:
            return
        self._motion = motion
        if self._started:
            self._stop_thread()
            self._start_thread()
        self._changed()

    def set_dark(self, dark: bool) -> None:
        """The display is asleep or locked: draw nothing until it is back."""
        self._dark = bool(dark)

    def ball(self) -> QRectF:
        """The square the picture fills now, on the screen."""
        return self._drawn().translated(QPointF(self.pos()))

    def covers(self, point: QPoint) -> bool:
        """Whether a point on the screen is on the ball, where a click means the orb."""
        return self._on_ball(QPointF(point - self.pos()))

    def place(self, available: QRect, spot: QPoint | None = None) -> None:
        """At `spot`, kept wholly on the usable screen, or bottom centre on the margin the bar keeps."""
        from .orb_spot import clamp_spot, home_spot

        self._bounds = QRect(available)
        self.move(clamp_spot(spot, available) if spot is not None else home_spot(available))
        self._fit_mask()

    # -- its size ---------------------------------------------------------------

    def _in_use(self) -> bool:
        return (not self._small_when_idle or look_for(self.state) is not LOOKS["idle"] or self._awake
                or self._open or self._dragging or self._clock() < self._flare_until)

    def _resize(self) -> None:
        """Bring the ball to the size it should have now, and come back for as long as that changes."""
        now = self._clock()
        if self._in_use():
            self._unused_since, goal = None, 1.0
        else:
            if self._unused_since is None:
                self._unused_since = now
            goal = REST_SCALE if now - self._unused_since >= LINGER_S else self._goal
        if goal != self._goal:
            self._goal, self._change = goal, (self.scale, now)
        before = self.scale
        if self.scale != self._goal:
            begun, since = self._change
            t = (now - since) / (GROW_S if self._goal == 1.0 else SHRINK_S)
            if t >= 1.0 or self._motion == "still":
                self.scale = self._goal
            else:
                curve = _ease if self._goal != 1.0 else _spring if self._motion == "full" else _ease_out
                self.scale = begun + (self._goal - begun) * curve(max(0.0, t))
        self._resting = self.scale == self._goal == REST_SCALE
        if self.scale != before:
            if self._dragging:
                self._drag_to(self._pointer)       # it grows around the hand that holds it
            self._fit_mask()
            self.update()
        # What to come back for: the next step, the end of a flare, or the end of the wait before it shrinks.
        if self.scale != self._goal:
            self._resizer.start(_STEP_MS)
        elif not self._small_when_idle:
            self._resizer.stop()
        elif self._unused_since is not None and self._goal == 1.0:
            self._resizer.start(math.ceil(1000 * max(0.0, self._unused_since + LINGER_S - now)) + 1)
        elif self._unused_since is None and now < self._flare_until:
            self._resizer.start(math.ceil(1000 * (self._flare_until - now)) + 1)

    def _drawn(self) -> QRectF:
        """The square the picture fills now, in the window."""
        share_x = share_y = 0.5
        if self._bounds is not None:
            share_x = (self.x() - self._bounds.x()) / max(1, self._bounds.width() - ORB_BOX)
            share_y = (self.y() - self._bounds.y()) / max(1, self._bounds.height() - ORB_BOX)
        room = ORB_BOX * (1.0 - self.scale)
        return QRectF(room * min(max(share_x, 0.0), 1.0), room * min(max(share_y, 0.0), 1.0),
                      ORB_BOX * self.scale, ORB_BOX * self.scale)

    def _on_ball(self, point: QPointF) -> bool:
        away = point - self._drawn().center()
        return math.hypot(away.x(), away.y()) <= max(MIN_CLICK_RADIUS, CLICK_RADIUS * self.scale)

    def _fit_mask(self) -> None:
        """Only the circle of the glow belongs to the orb. The rest of its square is nothing."""
        if self.scale != self._goal:
            self.clearMask()     # it is on its way through the square
        else:
            self.setMask(QRegion(self._drawn().toAlignedRect(), QRegion.RegionType.Ellipse))

    # -- frames ---------------------------------------------------------------

    def start(self) -> None:
        self._started = True
        self._start_thread()

    def stop(self) -> None:
        self._started = False
        self._stop_thread()

    def tick(self, dt: float) -> None:
        """Draw one frame now, on the calling thread. For tests; the frame thread does this itself."""
        self._image = _to_image(self._renderer.frame(dt, self._look(), small=self._resting))
        self.frames += 1
        self.update()

    def render_image(self) -> QImage:
        """Paint the orb into an image with a transparent background."""
        if self._image is None:
            self._draw_still()
        image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        # Drawn into a picture, a widget is moved by the corner of its mask. Move it back.
        self.render(image, self.mask().boundingRect().topLeft(), QRegion(), QWidget.RenderFlag.DrawChildren)
        return image

    def _start_thread(self) -> None:
        if self._motion == "still" or self._thread is not None:
            return
        # Its own event: a thread that outlived the last stop must still see that stop.
        self._stop = threading.Event()
        self._waiting = False
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="spelunking-orb", daemon=True)
        self._thread.start()

    def _stop_thread(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:
            self._stop.set()
            thread.join(timeout=2.0)

    def _rate(self) -> float:
        at_work, idle = _RATES[self._motion]
        busy = (look_for(self.state) is not LOOKS["idle"] or self._level > 0.05 or self._awake
                or self.scale != self._goal or self._clock() < self._flare_until)
        return at_work if busy else idle

    def _look(self) -> Look:
        now = self._clock()
        look = look_for(self.state)
        if look.tint_amount == 0.0 and (self._awake or now < self._flare_until):
            look = LOOKS["awake"]
        flicker = 0.0
        if self._error_since is not None:
            flicker = max(0.0, 1.0 - (now - self._error_since) / ERROR_FLICKER_S)
        if self._motion == "still":
            return dataclasses.replace(look, flicker=0.0, sparks=False)
        if self._motion == "calm":
            return dataclasses.replace(look, energy=look.energy * 0.6, level=self._level, flicker=flicker,
                                       sparks=False)
        return dataclasses.replace(look, level=self._level, flicker=flicker)

    def _run(self, stop: threading.Event) -> None:
        last = self._clock()
        try:
            while not stop.is_set():
                period = 1.0 / self._rate()
                if self._dark or self._waiting:
                    # Nobody can see it, or the window has not taken the last frame yet: draw nothing.
                    stop.wait(period)
                    last = self._clock()
                    continue
                now = self._clock()
                frame = self._renderer.frame(min(now - last, 0.25), self._look(), small=self._resting)
                last = now
                with self._lock:
                    self._pending = frame
                self._waiting = True
                self._frame_ready.emit()
                stop.wait(max(0.0, period - (self._clock() - now)))
        except Exception as err:  # a broken orb must never take the app with it
            self.failed.emit(type(err).__name__)

    def _take_frame(self) -> None:
        with self._lock:
            frame, self._pending = self._pending, None
        self._waiting = False
        if frame is not None:
            self._image = _to_image(frame)
            self.frames += 1
            self.update()

    def _changed(self) -> None:
        """Something about the look changed. With no frame thread, draw the new picture now."""
        if self._motion == "still" or self._thread is None:
            self._draw_still()

    def _draw_still(self) -> None:
        try:
            self._image = _to_image(self._renderer.still(self._look()))   # sharp at either size
        except Exception as err:
            self.failed.emit(type(err).__name__)
            return
        self.update()

    # -- Qt -------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._image is not None:
            painter.drawImage(self._drawn(), self._image, QRectF(self._image.rect()))
        if self._mic:
            self._paint_mark(painter)

    def _paint_mark(self, painter: QPainter) -> None:
        middle = self._drawn().center() + QPointF(MARK_OFFSET, MARK_OFFSET) * self.scale
        painter.save()
        painter.translate(middle)
        painter.scale(max(self.scale, MIN_MARK), max(self.scale, MIN_MARK))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_MARK_BACK)
        painter.drawEllipse(QRectF(-MARK_SIZE / 2, -MARK_SIZE / 2, MARK_SIZE, MARK_SIZE))
        if self._yielding:
            painter.setBrush(theme.TEXT)
            painter.drawRoundedRect(QRectF(-5.0, -4.5, 3.0, 9.0), 1.0, 1.0)
            painter.drawRoundedRect(QRectF(2.0, -4.5, 3.0, 9.0), 1.0, 1.0)
        else:
            painter.translate(-17 * 0.6, -17 * 0.6)   # the glyph is drawn in a 34 px box
            painter.scale(0.6, 0.6)
            paint_microphone(painter, theme.TEXT)
        painter.restore()

    # A press on the ball is a click if it lets go where it started, and a drag if it moves.

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_ball(event.position()):
            grip = (event.position() - self._drawn().center()) / self.scale
            self._press = (event.globalPosition().toPoint(), grip)
            self._dragging = False
            event.accept()
            return
        event.ignore()

    def mouseMoveEvent(self, event) -> None:
        if self._press is None:
            event.ignore()
            return
        self._pointer = event.globalPosition().toPoint()
        # A press that moves less than the system's drag distance is still a click.
        moved = self._pointer - self._press[0]
        if not self._dragging and moved.manhattanLength() < QApplication.startDragDistance():
            return
        if not self._dragging:
            self._dragging = True
            self._resize()
        self._drag_to(self._pointer)
        self.dragged.emit()
        event.accept()

    def _drag_to(self, pointer: QPoint) -> None:
        """Move so the ball is held where it was picked up, and stays on the usable screen."""
        middle = QPointF(pointer) - self._press[1] * self.scale
        if self._bounds is None:
            self.move((middle - self._drawn().center()).toPoint())
            return
        size, area = ORB_BOX * self.scale, self._bounds

        def along(at: float, start: int, length: int) -> int:
            share = (at - start - size / 2) / max(1.0, length - size)
            return start + round(min(max(share, 0.0), 1.0) * (length - ORB_BOX))

        self.move(along(middle.x(), area.x(), area.width()), along(middle.y(), area.y(), area.height()))

    def mouseReleaseEvent(self, event) -> None:
        if self._press is None or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self._press = None
        if self._dragging:
            self._dragging = False
            self._resize()
            self.dropped.emit()
        else:
            self.clicked.emit()
        event.accept()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if self.scale < 1.0:     # where the small ball sits in the window depends on where the window is
            self._fit_mask()
            self.update()

    def closeEvent(self, event) -> None:
        self.stop()
        super().closeEvent(event)
