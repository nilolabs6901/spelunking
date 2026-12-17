"""Where the orb sits on the screen, and where the text field goes around it.

Plain arithmetic on rectangles, so it tests without a window. A spot is kept as
a share of the usable screen (0 is the left or top edge, 1 the right or bottom),
so it lands in the same corner after the resolution changes.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QPoint, QRect, QSize

from .bar import BOTTOM_MARGIN, ORB_LIFT
from .orb import ORB_BOX

OVERLAP = ORB_BOX - ORB_LIFT   # how far the field reaches down over the orb's glow, short of the ball


def home_spot(available: QRect) -> QPoint:
    """Bottom centre, where the orb sits until it is moved."""
    return QPoint(available.x() + (available.width() - ORB_BOX) // 2,
                  available.y() + available.height() - BOTTOM_MARGIN - ORB_BOX)


def clamp_spot(top_left: QPoint, available: QRect) -> QPoint:
    """The nearest place where the whole orb is on the usable screen."""
    x = min(max(top_left.x(), available.x()), available.x() + available.width() - ORB_BOX)
    y = min(max(top_left.y(), available.y()), available.y() + available.height() - ORB_BOX)
    return QPoint(x, y)


def spot_of(top_left: QPoint, available: QRect) -> tuple[float, float]:
    """A place as a share of the room the orb has to move in."""
    room_x, room_y = max(1, available.width() - ORB_BOX), max(1, available.height() - ORB_BOX)
    spot = clamp_spot(top_left, available)
    return (round((spot.x() - available.x()) / room_x, 4), round((spot.y() - available.y()) / room_y, 4))


def spot_from(share: tuple[float, float], available: QRect) -> QPoint:
    room_x, room_y = available.width() - ORB_BOX, available.height() - ORB_BOX
    return clamp_spot(QPoint(available.x() + round(share[0] * room_x),
                             available.y() + round(share[1] * room_y)), available)


def screen_key(name: str, available: QRect) -> str:
    """Which screen a spot belongs to: its name and the size of its usable area."""
    plain = re.sub(r"[;=,]", " ", name or "screen").strip() or "screen"
    return f"{plain} {available.width()}x{available.height()}"


def read_spots(text: str) -> dict[str, tuple[float, float]]:
    """The saved spots. Anything that is not a key and two shares from 0 to 1 is ignored."""
    spots = {}
    for part in (text or "").split(";"):
        key, _, value = part.partition("=")
        try:
            x, y = (float(v) for v in value.split(","))
        except ValueError:
            continue
        if key.strip() and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
            spots[key.strip()] = (x, y)
    return spots


def write_spots(spots: dict[str, tuple[float, float]]) -> str:
    return ";".join(f"{key}={x},{y}" for key, (x, y) in spots.items())


def bar_near_orb(available: QRect, size: QSize, orb: QRect) -> QPoint:
    """Where the text field goes: centred on the orb and above it, or below it when
    there is no room above, and always wholly on the usable screen."""
    x = orb.x() + orb.width() // 2 - size.width() // 2
    x = min(max(x, available.x()), available.x() + available.width() - size.width())
    y = orb.y() + OVERLAP - size.height()
    if y < available.y():
        y = orb.y() + ORB_LIFT
    return QPoint(x, y)
