"""The command bar: a floating pill you type into, with the stop button,
microphone toggle and settings, and the approve or deny row above it."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPalette, QPen, QRegion
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget,
)

from ..config import Config
from . import theme

BAR_WIDTH = 600
PILL_HEIGHT = 56
# Clear of the Dock and of anything else that lives on the bottom edge.
BOTTOM_MARGIN = 104
# With the orb under it, the bar's bottom edge sits 14 px above the sphere: half the
# orb's box (92) plus the sphere's radius (57) plus that gap.
ORB_LIFT = 163
FADE_MS = 150

IDLE_PROMPT = "Ask Spelunking to do something on this Mac"
ACTIVITY = {
    "screenshot": "Looking at the screen",
    "zoom": "Looking closely",
    "click": "Clicking",
    "move": "Moving the pointer",
    "drag": "Dragging",
    "scroll": "Scrolling",
    "type_text": "Typing",
    "key": "Pressing keys",
    "wait": "Waiting",
    "open_app": "Opening an app",
    "open_url": "Opening a page",
    "annotate": "Pointing something out",
    "clear_annotations": "Tidying up",
    "confirm": "Asking you",
    "set_caption_style": "Restyling captions",
}


MIC_TIP = "Microphone"


def bar_position(available: QRect, size: QSize, lift: int = 0) -> QPoint:
    """Top-left corner that puts a bar of `size` at the bottom center of `available`,
    `lift` pixels higher when the orb sits under it."""
    x = available.x() + (available.width() - size.width()) // 2
    y = available.y() + available.height() - BOTTOM_MARGIN - lift - size.height()
    return QPoint(x, y)


class Panel(QWidget):
    """A dark translucent rounded panel."""

    def __init__(self, radius: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self.glass = False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(theme.GLASS_BORDER if self.glass else theme.PANEL_BORDER, 1))
        painter.setBrush(theme.GLASS if self.glass else theme.PANEL)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self._radius, self._radius)


class StatusDot(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._color = QColor(theme.GREY)

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(1, 1, 8, 8))


def paint_microphone(painter: QPainter, color: QColor) -> None:
    """The microphone glyph, drawn in a 34 px box. The orb draws the same one, smaller."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(13.5, 8, 7, 12), 3.5, 3.5)
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(10.5, 9.5, 13, 13), 180 * 16, 180 * 16)
    painter.drawLine(QPointF(17, 22.5), QPointF(17, 26))
    painter.drawLine(QPointF(13.5, 26), QPointF(20.5, 26))


class IconButton(QAbstractButton):
    """A round button with a drawn icon: "mic", "stop" or "settings"."""

    def __init__(self, kind: str, tip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.level = 0.0
        self.paused = False   # the microphone is yielding to another app: two bars over it
        self.setFixedSize(34, 34)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Clicking a button must not take the keyboard away from the text field.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        if hover or self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 44 if self.isDown() else 26))
            painter.drawEllipse(QRectF(0, 0, 34, 34))
        color = theme.TEXT if hover else theme.TEXT_DIM
        if self.kind == "stop":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.RED)
            painter.drawRoundedRect(QRectF(11, 11, 12, 12), 3, 3)
        elif self.kind == "mic":
            self._paint_mic(painter, theme.ACCENT if self.isChecked() else color)
        else:
            self._paint_sliders(painter, color)

    def _paint_mic(self, painter: QPainter, color: QColor) -> None:
        if self.isChecked():
            ring = QColor(theme.ACCENT)
            ring.setAlphaF(0.25 + 0.75 * self.level)
            painter.setPen(QPen(ring, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(1.5, 1.5, 31, 31))
        if self.paused:
            color = QColor(color)
            color.setAlphaF(0.4)
        paint_microphone(painter, color)
        if self.paused:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.AMBER)
            painter.drawRoundedRect(QRectF(21, 19, 3.4, 10), 1.5, 1.5)
            painter.drawRoundedRect(QRectF(26.6, 19, 3.4, 10), 1.5, 1.5)

    def _paint_sliders(self, painter: QPainter, color: QColor) -> None:
        pen = QPen(color, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(9.5, 13), QPointF(24.5, 13))
        painter.drawLine(QPointF(9.5, 21), QPointF(24.5, 21))
        painter.setPen(QPen(QColor(24, 24, 27), 1.5))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(20, 13), 3.2, 3.2)
        painter.drawEllipse(QPointF(14, 21), 3.2, 3.2)


def _label(text: str, size: int, color: QColor, weight: QFont.Weight = QFont.Weight.Normal) -> QLabel:
    label = QLabel(text)
    label.setFont(theme.ui_font(size, weight))
    label.setWordWrap(True)
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, color)
    label.setPalette(palette)
    return label


class OneLineLabel(QLabel):
    """One line of small text that ends in an ellipsis when it does not fit.

    Its width never asks for room, so the bar keeps its size whatever it says.
    `text()` stays the whole text.
    """

    def __init__(self, size: int, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFont(theme.ui_font(size))
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.WindowText, color)
        self.setPalette(palette)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # A text field draws its text 2 px in. Line up with the one above.
        self.setContentsMargins(2, 0, 0, 0)

    def shown_text(self) -> str:
        """The text as painted: cut with an ellipsis at the label's width."""
        width = self.contentsRect().width()
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, width)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(self.contentsRect(), int(align), self.shown_text())


def _button(text: str, primary: bool) -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setFont(theme.ui_font(14, QFont.Weight.DemiBold))
    background = theme.ACCENT.name() if primary else "rgba(255, 255, 255, 0.12)"
    pressed = "#2B82DB" if primary else "rgba(255, 255, 255, 0.2)"
    button.setStyleSheet(
        "QPushButton { background: %s; color: #FFFFFF; border: none; border-radius: 15px; "
        "padding: 7px 18px; min-width: 64px; } QPushButton:pressed { background: %s; }" % (background, pressed)
    )
    return button


class CommandBar(QWidget):
    submitted = Signal(str)
    stop_clicked = Signal()
    mic_toggled = Signal(bool)
    settings_clicked = Signal()
    approved = Signal()
    denied = Signal()
    focus_changed = Signal(bool)
    dismissed = Signal()
    resized = Signal()
    shown_changed = Signal(bool)

    def __init__(self, config: Config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self._state = "idle"
        self._activity = ""
        self._pause_note = ""
        self._available: QRect | None = None
        self._lift = 0
        self._orb: QRect | None = None
        self._base_opacity = 1.0
        self._fade: QPropertyAnimation | None = None
        self.revealed = True
        self.setWindowTitle("Spelunking")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.confirm_panel = self._build_confirm()
        self.notice = self._build_notice()
        self.pill = self._build_pill()
        outer.addWidget(self.confirm_panel)
        outer.addWidget(self.notice)
        outer.addWidget(self.pill)
        self.confirm_panel.hide()
        self.notice.hide()
        self.set_state("idle")

    # -- construction ---------------------------------------------------------

    def _build_pill(self) -> Panel:
        pill = Panel(PILL_HEIGHT / 2)
        pill.setFixedSize(BAR_WIDTH, PILL_HEIGHT)
        row = QHBoxLayout(pill)
        row.setContentsMargins(22, 0, 12, 0)
        row.setSpacing(10)
        self.dot = StatusDot()
        self.input = QLineEdit()
        self.input.setFrame(False)
        self.input.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.input.setFont(theme.ui_font(15))
        self.input.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #F5F5F7; "
            "selection-background-color: #3B9EFF; selection-color: #FFFFFF; }"
        )
        palette = self.input.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, theme.TEXT_DIM)
        self.input.setPalette(palette)
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)
        self.mic_button = IconButton("mic", MIC_TIP)
        self.mic_button.setCheckable(True)
        self.mic_button.clicked.connect(lambda checked: self.mic_toggled.emit(bool(checked)))
        self.stop_button = IconButton("stop", "Stop (or press Esc twice)")
        self.stop_button.clicked.connect(lambda: self.stop_clicked.emit())
        self.settings_button = IconButton("settings", "Settings")
        self.settings_button.clicked.connect(lambda: self.settings_clicked.emit())
        # What the last task used, in small print under the text field.
        self.usage_text = OneLineLabel(11, theme.TEXT_DIM)
        self.usage_text.hide()
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.input)
        column.addWidget(self.usage_text)
        row.addWidget(self.dot)
        row.addLayout(column, 1)
        # Centered as a block, so the text field alone sits where it always did.
        row.setAlignment(column, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.stop_button)
        row.addWidget(self.mic_button)
        row.addWidget(self.settings_button)
        return pill

    def _build_confirm(self) -> Panel:
        panel = Panel(18)
        panel.setFixedWidth(BAR_WIDTH)
        column = QVBoxLayout(panel)
        column.setContentsMargins(22, 16, 16, 14)
        column.setSpacing(6)
        column.addWidget(_label("Okay to go ahead?", 12, theme.TEXT_DIM, QFont.Weight.DemiBold))
        self.confirm_text = _label("", 15, theme.TEXT)
        column.addWidget(self.confirm_text)
        # How to approve by voice. Shown only while the microphone listens for its name.
        self.confirm_hint = _label("", 12, theme.TEXT_DIM)
        self.confirm_hint.hide()
        column.addWidget(self.confirm_hint)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.setSpacing(8)
        self.deny_button = _button("Deny", False)
        self.approve_button = _button("Approve", True)
        self.deny_button.clicked.connect(lambda: self.denied.emit())
        self.approve_button.clicked.connect(lambda: self.approved.emit())
        row.addStretch(1)
        row.addWidget(self.deny_button)
        row.addWidget(self.approve_button)
        column.addLayout(row)
        return panel

    def _build_notice(self) -> Panel:
        panel = Panel(14)
        panel.setFixedWidth(BAR_WIDTH)
        row = QHBoxLayout(panel)
        row.setContentsMargins(18, 10, 18, 10)
        self.notice_text = _label("", 13, theme.AMBER)
        row.addWidget(self.notice_text)
        return panel

    # -- slots ----------------------------------------------------------------

    def set_state(self, state: str) -> None:
        self._state = state
        self.dot.set_color(theme.DOT.get(state, theme.GREY))
        self.stop_button.setVisible(state in theme.BUSY_STATES)
        self._refresh_prompt()

    def set_pause_note(self, text: str) -> None:
        """Say why Spelunking is waiting, when it is not simply the user at work."""
        self._pause_note = text
        self._refresh_prompt()

    def set_activity(self, tool: str) -> None:
        self._activity = ACTIVITY.get(tool, "Working")
        self._refresh_prompt()

    def _refresh_prompt(self) -> None:
        state = self._state
        if state == "starting":
            prompt = "Getting ready. You can type already."
        elif state == "thinking":
            prompt = "Thinking. Type to steer."
        elif state == "acting":
            prompt = f"{self._activity or 'Working'}. Type to steer."
        elif state == "paused":
            prompt = self._pause_note or "Paused. You have control."
        elif state == "confirm":
            prompt = "Approve or deny above, or type what to do instead."
        else:
            prompt = IDLE_PROMPT
        self.input.setPlaceholderText(prompt)

    def show_confirm(self, summary: str) -> None:
        self.confirm_text.setText(summary)
        self.confirm_panel.show()

    def hide_confirm(self) -> None:
        self.confirm_panel.hide()

    def set_mic(self, on: bool) -> None:
        self.mic_button.setChecked(bool(on))
        if not on:
            self.set_level(-100.0)

    def set_level(self, db: float) -> None:
        self.mic_button.level = max(0.0, min(1.0, (db + 50.0) / 40.0))
        self.mic_button.update()

    def set_voice_hint(self, text: str) -> None:
        """The line inside a question that says how to approve by voice. "" hides it."""
        self.confirm_hint.setText(text or "")
        self.confirm_hint.setVisible(bool(text))

    def set_mic_yielding(self, on: bool, tip: str = "") -> None:
        """Show the microphone as waiting for another app to be done with it."""
        on = bool(on)
        tip = tip if on and tip else MIC_TIP
        if on != self.mic_button.paused or tip != self.mic_button.toolTip():
            self.mic_button.paused = on
            self.mic_button.setToolTip(tip)
            self.mic_button.update()

    def set_notice(self, text: str) -> None:
        self.notice_text.setText(text or "")
        self.notice.setVisible(bool(text))

    def set_usage(self, text: str) -> None:
        """Show what the last task used under the text field. "" hides the line."""
        self.usage_text.setText(text or "")
        self.usage_text.setVisible(bool(text))

    def set_glass(self, on: bool) -> None:
        """The dark blue glass look the bar wears over the orb."""
        for panel in self.findChildren(Panel):
            panel.glass = bool(on)
            panel.update()

    def set_anchor(self, orb: QRect | None) -> None:
        """Sit next to the orb at this place on the screen, or at the bottom centre with no orb."""
        self._orb = QRect(orb) if orb is not None else None
        self._reposition()

    def set_base_opacity(self, value: float) -> None:
        """How solid the bar is when it shows: fainter while Spelunking works."""
        self._base_opacity = float(value)
        if self.revealed:
            self._end_fade()
            self.setWindowOpacity(self._base_opacity)

    def reveal(self, on: bool, animate: bool = True) -> None:
        """Show the bar, or fold it away. Folded is fully see-through, not hidden: the
        window stays where it is, so nothing about it has to be set up again."""
        on = bool(on)
        changed = on != self.revealed
        target = self._base_opacity if on else 0.0
        self.revealed = on
        if not changed:
            # Asked for what it already is: leave a fade in progress alone.
            if self._fade is None:
                self.setWindowOpacity(target)
            return
        self._end_fade()
        if animate:
            fade = QPropertyAnimation(self, b"windowOpacity", self)
            fade.setDuration(FADE_MS)
            fade.setStartValue(self.windowOpacity())
            fade.setEndValue(target)
            fade.start()
            self._fade = fade
        else:
            self.setWindowOpacity(target)
        self.shown_changed.emit(on)

    def _end_fade(self) -> None:
        fade, self._fade = self._fade, None
        if fade is not None:
            fade.stop()
            fade.deleteLater()

    def focus_input(self) -> None:
        self.reveal(True, animate=False)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def place(self, available: QRect) -> None:
        """Anchor the bar to the bottom center of the usable screen area."""
        self._available = QRect(available)
        self._reposition()

    # -- internals ------------------------------------------------------------

    def _reposition(self) -> None:
        if self._available is None:
            return
        if self._orb is not None:
            from .orb_spot import bar_near_orb

            self.move(bar_near_orb(self._available, self.size(), self._orb))
        else:
            self.move(bar_position(self._available, self.size(), self._lift))

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.submitted.emit(text)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # The bar grows upward when the approve row or a notice appears.
        self._reposition()
        self.resized.emit()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.input:
            kind = event.type()
            if kind == QEvent.Type.FocusIn:
                self.focus_changed.emit(True)
            elif kind == QEvent.Type.FocusOut:
                self.focus_changed.emit(False)
            elif kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                if self.input.text():
                    self.input.clear()
                else:
                    self.dismissed.emit()
                return True
        return super().eventFilter(watched, event)

    def render_image(self) -> QImage:
        """Paint the bar into an image with a transparent background."""
        self.ensurePolished()
        self.layout().activate()
        self.adjustSize()
        image = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        self.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        return image
