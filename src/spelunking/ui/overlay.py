"""The screen overlay: a click-through layer over the whole display.

It shows a glow around the screen edge while Spelunking works, a halo where it
is about to click, the annotations Claude draws, and one caption panel above
the bar. Coordinates are logical points, which are the widget's own.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtWidgets import QWidget

from ..geometry import ScreenGeometry
from . import theme

HALO_RADIUS = 18
HALO_S = 1.2
RIPPLE_S = 0.45
RIPPLE_GROWTH = 30
FADE_IN_S = 0.12
FADE_OUT_S = 0.35
BORDER_WIDTH = 16
BORDER_ALPHA = 150
CAPTION_MAX_WIDTH = 760
CAPTION_PAD_X = 18
CAPTION_PAD_Y = 12
CAPTION_GAP = 14
CAPTION_RADIUS = 14
SHAPE_SIZES = {"circle": 3, "box": 4, "arrow": 4, "label": 2}


@dataclass
class Annotation:
    shape: str
    points: tuple[float, ...]
    label: str | None
    start: float
    end: float


def _alpha(start: float, end: float, now: float) -> float:
    """Opacity of something that fades in at `start` and out before `end`."""
    if now >= end:
        return 0.0
    return max(0.0, min(1.0, (now - start) / FADE_IN_S, (end - now) / FADE_OUT_S))


def _changing(start: float, end: float, now: float) -> bool:
    return now < end and (now < start + FADE_IN_S or now >= end - FADE_OUT_S)


def _caption_seconds(text: str, kind: str) -> float:
    if kind == "heard":
        return 3.0
    if kind == "error":
        return 9.0
    return min(14.0, max(4.0, 1.5 + 0.055 * len(text)))


class Overlay(QWidget):
    def __init__(
        self,
        geometry: ScreenGeometry,
        clock: Callable[[], float] = time.monotonic,
        text_color: str = "",
        background_color: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._clock = clock
        self.state = "idle"
        self.annotations: list[Annotation] = []
        self.caption_text: str | None = None
        self._caption_kind = "info"
        self._caption_start = 0.0
        self._caption_end = 0.0
        self._halo: tuple[float, float, float, bool] | None = None
        self._text_color = QColor(theme.TEXT)
        self._background = QColor(theme.PANEL)
        self.setWindowTitle("Spelunking overlay")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(0, 0, geometry.logical_w, geometry.logical_h)
        self._anchor = geometry.logical_h - 180
        # Repaints at 60 Hz only while something is fading or moving.
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.tick)
        # Wakes the overlay when the next fade-out is due.
        self._wake = QTimer(self)
        self._wake.setSingleShot(True)
        self._wake.timeout.connect(self.tick)
        self.set_caption_style(text_color or None, background_color or None)

    # -- slots ----------------------------------------------------------------

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def caption(self, text: str, kind: str = "info") -> None:
        text = (text or "").strip()
        if not text:
            return
        now = self._clock()
        self.caption_text = text
        self._caption_kind = kind
        self._caption_start = now
        self._caption_end = now + _caption_seconds(text, kind)
        self._schedule(now)

    def annotate(self, shape: str, points, label: str | None, seconds: float) -> None:
        try:
            numbers = tuple(float(n) for n in points)
            life = float(seconds)
        except (TypeError, ValueError):
            return
        if SHAPE_SIZES.get(shape) != len(numbers) or not all(math.isfinite(n) for n in numbers):
            return
        if shape == "label" and not label:
            return
        now = self._clock()
        self.annotations.append(Annotation(shape, numbers, label or None, now, now + max(0.5, life)))
        self._schedule(now)

    def clear_annotations(self) -> None:
        self.annotations = []
        self._schedule(self._clock())

    def cursor(self, x: float, y: float, click: bool = False) -> None:
        now = self._clock()
        self._halo = (float(x), float(y), now, bool(click))
        self._schedule(now)

    def set_caption_style(self, text_color: str | None, background_color: str | None) -> None:
        if text_color:
            color = QColor(text_color)
            if color.isValid():
                self._text_color = color
        if background_color:
            color = QColor(background_color)
            if color.isValid():
                if color.alpha() == 255:
                    color.setAlpha(theme.PANEL.alpha())
                self._background = color
        self.update()

    def set_caption_anchor(self, y: int, below: int | None = None) -> None:
        """Captions sit just above this line, normally the top of the bar. When there is no
        room above it, they sit just below `below`, the bottom of what is in the way."""
        self._anchor = int(y)
        self._below = None if below is None else int(below)
        self.update()

    def tick(self) -> None:
        """Drop what has expired and decide whether to keep animating."""
        now = self._clock()
        self.annotations = [a for a in self.annotations if now < a.end]
        if self.caption_text is not None and now >= self._caption_end:
            self.caption_text = None
        if self._halo is not None and now >= self._halo[2] + HALO_S:
            self._halo = None
        self._schedule(now)

    # -- timing ---------------------------------------------------------------

    @property
    def animating(self) -> bool:
        return self._timer.isActive()

    def _spans(self) -> list[tuple[float, float]]:
        spans = [(a.start, a.end) for a in self.annotations]
        if self.caption_text is not None:
            spans.append((self._caption_start, self._caption_end))
        return spans

    def _schedule(self, now: float) -> None:
        spans = self._spans()
        busy = self._halo is not None or any(_changing(start, end, now) for start, end in spans)
        if busy and not self._timer.isActive():
            self._timer.start()
        elif not busy and self._timer.isActive():
            self._timer.stop()
        upcoming = [end - FADE_OUT_S for _, end in spans if end - FADE_OUT_S > now]
        if upcoming and not busy:
            self._wake.start(int((min(upcoming) - now) * 1000) + 1)
        else:
            self._wake.stop()
        self.update()

    # -- painting -------------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        self.paint(painter, self._clock())
        painter.end()

    def render_image(self) -> QImage:
        image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        self.paint(painter, self._clock())
        painter.end()
        return image

    def render_to(self, path) -> None:
        self.render_image().save(str(path))

    def paint(self, painter: QPainter, now: float) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self._paint_border(painter)
        for item in self.annotations:
            self._paint_annotation(painter, item, _alpha(item.start, item.end, now))
        self._paint_halo(painter, now)
        self._paint_caption(painter, now)

    def _paint_border(self, painter: QPainter) -> None:
        color = theme.BORDER.get(self.state)
        if color is None:
            return
        w, h, b = self.width(), self.height(), BORDER_WIDTH
        strong = QColor(color)
        strong.setAlpha(BORDER_ALPHA)
        clear = QColor(color)
        clear.setAlpha(0)
        edges = (
            (QRectF(0, 0, w, b), QPointF(0, 0), QPointF(0, b)),
            (QRectF(0, h - b, w, b), QPointF(0, h), QPointF(0, h - b)),
            (QRectF(0, 0, b, h), QPointF(0, 0), QPointF(b, 0)),
            (QRectF(w - b, 0, b, h), QPointF(w, 0), QPointF(w - b, 0)),
        )
        for rect, start, stop in edges:
            gradient = QLinearGradient(start, stop)
            gradient.setColorAt(0.0, strong)
            gradient.setColorAt(1.0, clear)
            painter.fillRect(rect, gradient)

    def _stroke(self, painter: QPainter, path: QPainterPath, alpha: float) -> None:
        """A bright line with a dark edge, readable on any background."""
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in ((theme.with_alpha(QColor(0, 0, 0, 120), alpha), 6.5),
                             (theme.with_alpha(theme.ANNOTATION, alpha), 3.5)):
            pen = QPen(color, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(path)

    def _paint_annotation(self, painter: QPainter, item: Annotation, alpha: float) -> None:
        if alpha <= 0:
            return
        p = item.points
        path = QPainterPath()
        label_at = QPointF(p[0], p[1])
        if item.shape == "circle":
            x, y, r = p
            path.addEllipse(QPointF(x, y), r, r)
            label_at = QPointF(x, y - r - 12)
        elif item.shape == "box":
            rect = QRectF(QPointF(p[0], p[1]), QPointF(p[2], p[3])).normalized()
            path.addRoundedRect(rect, 6, 6)
            label_at = QPointF(rect.center().x(), rect.top() - 12)
        elif item.shape == "arrow":
            tail, tip = QPointF(p[0], p[1]), QPointF(p[2], p[3])
            angle = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
            path.moveTo(tail)
            path.lineTo(tip)
            for side in (-1, 1):
                wing = angle + math.pi + side * math.radians(26)
                path.moveTo(tip)
                path.lineTo(QPointF(tip.x() + 18 * math.cos(wing), tip.y() + 18 * math.sin(wing)))
            label_at = QPointF(tail.x(), tail.y() - 16)
        else:  # label: a dot on the spot, the text beside it
            path.addEllipse(QPointF(p[0], p[1]), 4, 4)
            label_at = QPointF(p[0], p[1] - 16)
        self._stroke(painter, path, alpha)
        if item.label:
            self._paint_label(painter, item.label, label_at, alpha)

    def _paint_label(self, painter: QPainter, text: str, anchor: QPointF, alpha: float) -> None:
        """A small filled tag centered above `anchor`, kept on screen."""
        font = theme.ui_font(14, QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 20
        height = metrics.height() + 10
        x = min(max(8.0, anchor.x() - width / 2), self.width() - width - 8.0)
        y = min(max(8.0, anchor.y() - height), self.height() - height - 8.0)
        rect = QRectF(x, y, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.with_alpha(theme.ANNOTATION, alpha))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setFont(font)
        painter.setPen(theme.with_alpha(QColor("#FFFFFF"), alpha))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_halo(self, painter: QPainter, now: float) -> None:
        if self._halo is None:
            return
        x, y, start, click = self._halo
        alpha = _alpha(start, start + HALO_S, now)
        if alpha <= 0:
            return
        center = QPointF(x, y)
        painter.setBrush(theme.with_alpha(QColor(59, 158, 255, 26), alpha))
        painter.setPen(QPen(theme.with_alpha(theme.ACCENT, alpha), 3))
        painter.drawEllipse(center, HALO_RADIUS, HALO_RADIUS)
        age = now - start
        if click and 0 <= age < RIPPLE_S:
            progress = age / RIPPLE_S
            radius = HALO_RADIUS + RIPPLE_GROWTH * progress
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(theme.with_alpha(theme.ACCENT, 1.0 - progress), 2.5))
            painter.drawEllipse(center, radius, radius)

    def _caption_shown(self) -> str:
        text = self.caption_text or ""
        return f"“{text}”" if self._caption_kind == "heard" else text

    def _caption_font(self) -> QFont:
        return theme.ui_font(16, QFont.Weight.Medium, italic=self._caption_kind == "heard")

    def caption_rect(self) -> QRect:
        """Where the caption panel is drawn. Empty when there is no caption."""
        if self.caption_text is None:
            return QRect()
        metrics = QFontMetrics(self._caption_font())
        room = QRect(0, 0, CAPTION_MAX_WIDTH - 2 * CAPTION_PAD_X, 100_000)
        flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignHCenter)
        text = metrics.boundingRect(room, flags, self._caption_shown())
        width = min(CAPTION_MAX_WIDTH, text.width() + 2 * CAPTION_PAD_X + 2)
        height = text.height() + 2 * CAPTION_PAD_Y
        top = self._anchor - CAPTION_GAP - height
        if top < 0 and getattr(self, "_below", None) is not None:
            top = self._below + CAPTION_GAP
        return QRect((self.width() - width) // 2, top, width, height)

    def _paint_caption(self, painter: QPainter, now: float) -> None:
        if self.caption_text is None:
            return
        alpha = _alpha(self._caption_start, self._caption_end, now)
        if alpha <= 0:
            return
        rect = self.caption_rect()
        panel = QRectF(rect)
        painter.setPen(QPen(theme.with_alpha(theme.PANEL_BORDER, alpha), 1))
        painter.setBrush(theme.with_alpha(self._background, alpha))
        painter.drawRoundedRect(panel.adjusted(0.5, 0.5, -0.5, -0.5), CAPTION_RADIUS, CAPTION_RADIUS)
        color = QColor(self._text_color)
        if self._caption_kind == "error":
            color = QColor(theme.RED)
        elif self._caption_kind == "heard":
            color.setAlphaF(color.alphaF() * 0.75)
        painter.setFont(self._caption_font())
        painter.setPen(theme.with_alpha(color, alpha))
        inner = rect.adjusted(CAPTION_PAD_X, CAPTION_PAD_Y, -CAPTION_PAD_X, -CAPTION_PAD_Y)
        flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignCenter)
        painter.drawText(inner, flags, self._caption_shown())
