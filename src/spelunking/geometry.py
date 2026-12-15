"""Coordinate spaces.

Three spaces exist and only this module converts between them:

- logical: points in Quartz global coordinates on the main display. The
  Controller works in these.
- pixel: native capture pixels (2x logical on a Retina display).
- model: pixels of the screenshot Claude sees. Claude's coordinates are these.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MIN_REGION_PX = 16


@dataclass(frozen=True)
class ScreenGeometry:
    logical_w: int
    logical_h: int
    pixel_w: int
    pixel_h: int
    model_w: int
    model_h: int

    @classmethod
    def fit(
        cls,
        logical_w: int,
        logical_h: int,
        pixel_w: int,
        pixel_h: int,
        max_w: int = 1280,
        max_pixels: int = 1_000_000,
    ) -> "ScreenGeometry":
        """Pick the screenshot size: never upscale, respect both limits."""
        scale = min(
            1.0,
            max_w / logical_w,
            math.sqrt(max_pixels / (logical_w * logical_h)),
        )
        # Floor (with a hair of tolerance for float error) so limits are never exceeded.
        model_w = max(1, int(logical_w * scale + 1e-6))
        model_h = max(1, int(logical_h * scale + 1e-6))
        return cls(int(logical_w), int(logical_h), int(pixel_w), int(pixel_h), model_w, model_h)

    def contains(self, x: float, y: float) -> bool:
        """True when a model coordinate is inside the screenshot."""
        return 0 <= x < self.model_w and 0 <= y < self.model_h

    def to_logical(self, x: float, y: float) -> tuple[float, float]:
        """Model pixel -> logical point, clamped inside the display."""
        lx = x * self.logical_w / self.model_w
        ly = y * self.logical_h / self.model_h
        return (
            float(min(max(lx, 0.0), self.logical_w - 1)),
            float(min(max(ly, 0.0), self.logical_h - 1)),
        )

    def to_model(self, x: float, y: float) -> tuple[int, int]:
        """Logical point -> model pixel, clamped inside the screenshot."""
        mx = int(x * self.model_w / self.logical_w)
        my = int(y * self.model_h / self.logical_h)
        return (min(max(mx, 0), self.model_w - 1), min(max(my, 0), self.model_h - 1))

    def region_to_pixels(self, x0: float, y0: float, x1: float, y1: float) -> tuple[int, int, int, int]:
        """Model region -> native pixel box (left, top, right, bottom).

        Corners may come in any order. The box is clamped to the display and
        grown to at least MIN_REGION_PX on each side.
        """
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        fx = self.pixel_w / self.model_w
        fy = self.pixel_h / self.model_h
        box = [left * fx, top * fy, right * fx, bottom * fy]
        for lo, hi, limit in ((0, 2, self.pixel_w), (1, 3, self.pixel_h)):
            box[lo] = min(max(box[lo], 0.0), float(limit))
            box[hi] = min(max(box[hi], 0.0), float(limit))
            if box[hi] - box[lo] < MIN_REGION_PX:
                center = (box[lo] + box[hi]) / 2
                box[lo] = center - MIN_REGION_PX / 2
                box[hi] = center + MIN_REGION_PX / 2
                if box[lo] < 0:
                    box[lo], box[hi] = 0.0, float(MIN_REGION_PX)
                if box[hi] > limit:
                    box[lo], box[hi] = float(limit - MIN_REGION_PX), float(limit)
        return (int(box[0]), int(box[1]), int(math.ceil(box[2])), int(math.ceil(box[3])))
