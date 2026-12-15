"""Mouse speed profiles and eased cursor paths."""

from __future__ import annotations

import math

# Points per second.
SPEEDS: dict[str, float] = {"slow": 600.0, "normal": 1500.0, "fast": 4000.0, "instant": math.inf}
MAX_DURATION = 1.2
MIN_DURATION = 0.04


def move_duration(distance: float, speed: str) -> float:
    """Seconds a cursor move of `distance` points should take."""
    velocity = SPEEDS.get(speed, SPEEDS["normal"])
    if math.isinf(velocity) or distance <= 0:
        return 0.0
    return min(MAX_DURATION, max(MIN_DURATION, distance / velocity))


def path(x0: float, y0: float, x1: float, y1: float, duration: float, hz: int = 120) -> list[tuple[float, float]]:
    """Points to visit, ending exactly on the target. Eased in and out."""
    if duration <= 0:
        return [(float(x1), float(y1))]
    steps = max(2, int(duration * hz))
    points = []
    for i in range(1, steps):
        t = i / steps
        eased = t * t * (3 - 2 * t)
        points.append((x0 + (x1 - x0) * eased, y0 + (y1 - y0) * eased))
    points.append((float(x1), float(y1)))
    return points
