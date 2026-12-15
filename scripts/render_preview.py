"""Render the bar and overlay to PNG files without a display.

    QT_QPA_PLATFORM=offscreen python scripts/render_preview.py OUT_DIR

Draws a stand-in desktop, then the overlay and the bar on top of it, in a few
states. Use it to check interface changes on any machine.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from spelunking.config import Config  # noqa: E402
from spelunking.geometry import ScreenGeometry  # noqa: E402
from spelunking.ui.bar import CommandBar, bar_position  # noqa: E402
from spelunking.ui.overlay import Overlay  # noqa: E402

W, H = 1920, 1080


def desktop() -> QImage:
    image = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, W, H)
    gradient.setColorAt(0, QColor("#27496D"))
    gradient.setColorAt(1, QColor("#8E5572"))
    painter.fillRect(0, 0, W, H, gradient)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#F4F4F5"))
    painter.drawRoundedRect(QRectF(180, 120, 1100, 700), 12, 12)
    painter.setBrush(QColor("#E4E4E7"))
    painter.drawRoundedRect(QRectF(180, 120, 1100, 52), 12, 12)
    painter.setBrush(QColor("#FFFFFF"))
    for row in range(8):
        painter.drawRoundedRect(QRectF(220, 200 + row * 70, 1020, 56), 8, 8)
    painter.setBrush(QColor("#1F2937"))
    painter.drawRoundedRect(QRectF(1340, 220, 460, 520), 12, 12)
    painter.end()
    return image


def compose(name: str, out: Path, overlay: Overlay, bar: CommandBar) -> None:
    scene = desktop()
    painter = QPainter(scene)
    painter.drawImage(0, 0, overlay.render_image())
    shot = bar.render_image()
    at = bar_position(QRect(0, 0, W, H), shot.size())
    painter.drawImage(at, shot)
    painter.end()
    scene.save(str(out / f"{name}.png"))
    crop = scene.copy(QRect(at.x() - 110, at.y() - 150, shot.width() + 220, shot.height() + 190))
    crop.save(str(out / f"{name}-bar.png"))


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "preview")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    geometry = ScreenGeometry.fit(W, H, W, H)
    now = [100.0]

    def scene(state: str):
        overlay = Overlay(geometry, clock=lambda: now[0])
        bar = CommandBar(Config())
        overlay.set_state(state)
        bar.set_state(state)
        return overlay, bar

    def settle(overlay: Overlay, bar: CommandBar) -> None:
        size = bar.render_image().size()
        overlay.set_caption_anchor(bar_position(QRect(0, 0, W, H), size).y())
        now[0] += 0.3

    overlay, bar = scene("idle")
    settle(overlay, bar)
    compose("1-idle", out, overlay, bar)

    overlay, bar = scene("acting")
    bar.set_activity("click")
    bar.set_mic(True)
    bar.set_level(-18.0)
    overlay.caption("Opening the March invoice so I can check the total against the spreadsheet.", "info")
    overlay.annotate("circle", (730.0, 438.0, 34.0), "This one", 8.0)
    overlay.annotate("box", (1340.0, 220.0, 1800.0, 740.0), "Preview", 8.0)
    overlay.annotate("arrow", (1000.0, 880.0, 760.0, 470.0), None, 8.0)
    overlay.cursor(730.0, 438.0, True)
    settle(overlay, bar)
    compose("2-acting", out, overlay, bar)

    overlay, bar = scene("confirm")
    bar.show_confirm("Send the reply to Dana Whitfield with the March invoice attached?")
    bar.set_notice("Claude usage is at 92% of the 5-hour limit.")
    overlay.caption("The reply is ready. I need your okay before I send it.", "info")
    settle(overlay, bar)
    compose("3-confirm", out, overlay, bar)

    overlay, bar = scene("paused")
    overlay.caption("open my inbox and find the email from Dana", "heard")
    overlay.annotate("label", (520.0, 300.0), "Unread", 8.0)
    settle(overlay, bar)
    compose("4-paused", out, overlay, bar)

    overlay, bar = scene("idle")
    bar.set_usage("Last task about $0.002 · $0.04 since launch · billed to your API account")
    settle(overlay, bar)
    compose("5-usage", out, overlay, bar)

    overlay, bar = scene("acting")
    bar.set_activity("type_text")
    bar.set_usage("Last task about $12.30 · $123.45 since launch · billed to your API account")
    overlay.caption("Typing the reply.", "info")
    settle(overlay, bar)
    compose("6-usage-busy", out, overlay, bar)

    del app
    print(f"wrote previews to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
