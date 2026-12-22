"""Colors and fonts shared by the bar and the overlay."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

PANEL = QColor(24, 24, 27, 238)
PANEL_BORDER = QColor(255, 255, 255, 36)
# The bar over the orb: dark blue glass with a thin cyan edge.
GLASS = QColor(7, 16, 34, 232)
GLASS_BORDER = QColor(120, 200, 255, 105)
TEXT = QColor("#F5F5F7")
TEXT_DIM = QColor(235, 235, 245, 150)
ACCENT = QColor("#3B9EFF")
AMBER = QColor("#FFB340")
PURPLE = QColor("#BF5AF2")
RED = QColor("#FF5F57")
GREY = QColor(142, 142, 147)
ANNOTATION = QColor("#FF3B81")

# The dot in the bar.
DOT = {
    "starting": AMBER,
    "thinking": ACCENT,
    "acting": ACCENT,
    "paused": AMBER,
    "confirm": PURPLE,
    "error": RED,
}
# The glow around the screen edge while Spelunking is at work.
BORDER = {
    "thinking": ACCENT,
    "acting": ACCENT,
    "paused": AMBER,
    "confirm": PURPLE,
}
BUSY_STATES = ("starting", "thinking", "acting", "paused", "confirm")


def ui_font(pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal, italic: bool = False) -> QFont:
    font = QFont()
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setItalic(italic)
    return font


def with_alpha(color: QColor, alpha: float) -> QColor:
    """A copy of `color` with its opacity scaled by `alpha` (0 to 1)."""
    out = QColor(color)
    out.setAlphaF(max(0.0, min(1.0, color.alphaF() * alpha)))
    return out
