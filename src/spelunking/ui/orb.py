"""The orb: a small window that shows the state as motion and colour.

Frames are drawn by `OrbRenderer` on a thread of their own. The window paints
the newest frame and never waits for one. A click on the orb is reported; what
it does is the app's business.
"""

from __future__ import annotations

import dataclasses
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from . import theme
from .bar import paint_microphone
from .orb_render import FRAME, Look, OrbRenderer

ORB_BOX = 184
DISC_RADIUS = 57            # the sphere itself; the glow reaches the edge of the box
CLICK_RADIUS = DISC_RADIUS + 8   # the ball and a finger's width of its glow: what looks like something to click
FLARE_S = 0.6
ERROR_FLICKER_S = 0.8
MARK_OFFSET = 44            # the microphone mark sits this far right of and below the middle
MARK_SIZE = 22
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

    def __init__(self, texture: np.ndarray, motion: str = "full", parent: QWidget | None = None) -> None:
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
        # Only the circle of the glow belongs to the orb. The corners of its square are nothing.
        self.setMask(QRegion(0, 0, ORB_BOX, ORB_BOX, QRegion.RegionType.Ellipse))

        self.state = "idle"
        self.frames = 0
        self._renderer = OrbRenderer(texture, FRAME)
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

    # -- what the app sets ----------------------------------------------------

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self._error_since = self._clock() if state == "error" else None
        self.state = state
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

    def set_awake(self, on: bool) -> None:
        """Hold the awake look while it waits for the sentence after its name."""
        if on != self._awake:
            self._awake = on
            self._changed()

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

    def covers(self, point: QPoint) -> bool:
        """Whether a point on the screen is on the ball, where a click means the orb."""
        dx = point.x() - (self.x() + ORB_BOX / 2)
        dy = point.y() - (self.y() + ORB_BOX / 2)
        return dx * dx + dy * dy <= CLICK_RADIUS ** 2

    def place(self, available: QRect, spot: QPoint | None = None) -> None:
        """At `spot`, kept wholly on the usable screen, or bottom centre on the margin the bar keeps."""
        from .orb_spot import clamp_spot, home_spot

        self._bounds = QRect(available)
        self.move(clamp_spot(spot, available) if spot is not None else home_spot(available))

    # -- frames ---------------------------------------------------------------

    def start(self) -> None:
        self._started = True
        self._start_thread()

    def stop(self) -> None:
        self._started = False
        self._stop_thread()

    def tick(self, dt: float) -> None:
        """Draw one frame now, on the calling thread. For tests; the frame thread does this itself."""
        self._image = _to_image(self._renderer.frame(dt, self._look()))
        self.frames += 1
        self.update()

    def render_image(self) -> QImage:
        """Paint the orb into an image with a transparent background."""
        if self._image is None:
            self._draw_still()
        image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        self.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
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
                or self._clock() < self._flare_until)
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
                frame = self._renderer.frame(min(now - last, 0.25), self._look())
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
            self._image = _to_image(self._renderer.still(self._look()))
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
            painter.drawImage(self.rect(), self._image)
        if self._mic:
            self._paint_mark(painter)

    def _paint_mark(self, painter: QPainter) -> None:
        cx = cy = ORB_BOX / 2 + MARK_OFFSET
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_MARK_BACK)
        painter.drawEllipse(QRectF(cx - MARK_SIZE / 2, cy - MARK_SIZE / 2, MARK_SIZE, MARK_SIZE))
        if self._yielding:
            painter.setBrush(theme.TEXT)
            painter.drawRoundedRect(QRectF(cx - 5.0, cy - 4.5, 3.0, 9.0), 1.0, 1.0)
            painter.drawRoundedRect(QRectF(cx + 2.0, cy - 4.5, 3.0, 9.0), 1.0, 1.0)
            return
        painter.save()
        painter.translate(cx - 17 * 0.6, cy - 17 * 0.6)   # the glyph is drawn in a 34 px box
        painter.scale(0.6, 0.6)
        paint_microphone(painter, theme.TEXT)
        painter.restore()

    # A press on the ball is a click if it lets go where it started, and a drag if it moves.

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            middle = ORB_BOX / 2
            pos = event.position()
            if (pos.x() - middle) ** 2 + (pos.y() - middle) ** 2 <= CLICK_RADIUS ** 2:
                self._press = (event.globalPosition().toPoint(), self.pos())
                self._dragging = False
                event.accept()
                return
        event.ignore()

    def mouseMoveEvent(self, event) -> None:
        press = getattr(self, "_press", None)
        if press is None:
            event.ignore()
            return
        moved = event.globalPosition().toPoint() - press[0]
        # A press that moves less than the system's drag distance is still a click.
        if not self._dragging and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._dragging = True
        spot = press[1] + moved
        bounds = getattr(self, "_bounds", None)
        if bounds is not None:
            from .orb_spot import clamp_spot

            spot = clamp_spot(spot, bounds)
        self.move(spot)
        self.dragged.emit()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        press, self._press = getattr(self, "_press", None), None
        if press is None or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        if self._dragging:
            self._dragging = False
            self.dropped.emit()
        else:
            self.clicked.emit()
        event.accept()

    def closeEvent(self, event) -> None:
        self.stop()
        super().closeEvent(event)
