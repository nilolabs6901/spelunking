"""Carries events from the agent, voice and tap threads to the Qt main thread.

Signals emitted from another thread are queued to the thread of the receiving
widget, so nothing here touches a widget directly.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..messages import limit_message
from ..usage import TaskUsage


class UiBridge(QObject):
    """Implements SessionListener and OverlaySink by emitting signals."""

    state = Signal(str)
    text = Signal(str)
    tool = Signal(str)
    done = Signal(bool, str)
    error = Signal(str)
    limit = Signal(str)
    usage = Signal(object)
    confirm = Signal(str)
    confirm_done = Signal()
    heard = Signal(str)
    caption_sig = Signal(str, str)
    annotate_sig = Signal(str, object, object, float)
    clear_sig = Signal()
    cursor_sig = Signal(float, float, bool)
    style_sig = Signal(object, object)
    level = Signal(float)

    # -- SessionListener ----------------------------------------------------

    def on_state(self, state: str) -> None:
        self.state.emit(state)

    def on_text(self, text: str) -> None:
        self.text.emit(text)

    def on_tool(self, name: str, args: dict) -> None:
        self.tool.emit(name)

    def on_done(self, ok: bool, summary: str | None) -> None:
        self.done.emit(bool(ok), summary or "")

    def on_error(self, message: str) -> None:
        self.error.emit(message)

    def on_limit(self, kind: str | None, utilization: float | None, status: str) -> None:
        message = limit_message(kind, utilization, status)
        if message:
            self.limit.emit(message)

    def on_usage(self, usage: TaskUsage) -> None:
        self.usage.emit(usage)

    def on_confirm(self, summary: str) -> None:
        self.confirm.emit(summary)

    def on_confirm_done(self) -> None:
        self.confirm_done.emit()

    def on_heard(self, text: str) -> None:
        self.heard.emit(text)

    # -- OverlaySink --------------------------------------------------------

    def caption(self, text: str, kind: str = "info") -> None:
        self.caption_sig.emit(text, kind)

    def annotate(self, shape: str, points: tuple, label: str | None, seconds: float) -> None:
        self.annotate_sig.emit(shape, tuple(points), label, float(seconds))

    def clear_annotations(self) -> None:
        self.clear_sig.emit()

    def cursor(self, x: float, y: float, click: bool = False) -> None:
        self.cursor_sig.emit(float(x), float(y), bool(click))

    def set_caption_style(self, text_color: str | None, background_color: str | None) -> None:
        self.style_sig.emit(text_color, background_color)

    # -- microphone ---------------------------------------------------------

    def on_level(self, db: float) -> None:
        self.level.emit(float(db))
