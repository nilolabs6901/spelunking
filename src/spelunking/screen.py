"""Screen capture interface and image helpers."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Protocol

from .geometry import ScreenGeometry

MAX_UPSCALE = 2.0


@dataclass
class Shot:
    data: bytes
    mime: str
    width: int
    height: int


class Screen(Protocol):
    def geometry(self) -> ScreenGeometry: ...
    def capture(self) -> Shot: ...
    def capture_region(self, box_px: tuple[int, int, int, int]) -> Shot: ...
    def frontmost_app(self) -> str | None: ...


def fit_size(w: int, h: int, max_w: int, max_h: int) -> tuple[int, int]:
    """Size to show a w x h region at: shrink to fit, or enlarge small regions
    up to MAX_UPSCALE so fine text stays legible."""
    scale = min(max_w / w, max_h / h, MAX_UPSCALE)
    return (max(1, int(w * scale + 1e-6)), max(1, int(h * scale + 1e-6)))


def encode(image, fmt: str = "jpeg", quality: int = 85) -> tuple[bytes, str]:
    """Encode a PIL image. Returns (bytes, mime type)."""
    buf = io.BytesIO()
    if fmt == "png":
        image.save(buf, format="PNG")
        return buf.getvalue(), "image/png"
    if image.mode != "RGB":
        image = image.convert("RGB")
    image.save(buf, format="JPEG", quality=quality)
    return buf.getvalue(), "image/jpeg"


class FakeScreen:
    """A synthetic display for tests and --demo."""

    def __init__(self, geometry: ScreenGeometry, fmt: str = "jpeg", quality: int = 85) -> None:
        self._geometry = geometry
        self._fmt = fmt
        self._quality = quality
        self.captures = 0
        self.regions: list[tuple[int, int, int, int]] = []

    def geometry(self) -> ScreenGeometry:
        return self._geometry

    def _image(self, size: tuple[int, int]):
        from PIL import Image

        return Image.linear_gradient("L").resize(size).convert("RGB")

    def capture(self) -> Shot:
        self.captures += 1
        g = self._geometry
        data, mime = encode(self._image((g.model_w, g.model_h)), self._fmt, self._quality)
        return Shot(data, mime, g.model_w, g.model_h)

    def capture_region(self, box_px: tuple[int, int, int, int]) -> Shot:
        self.regions.append(tuple(box_px))
        g = self._geometry
        w, h = fit_size(box_px[2] - box_px[0], box_px[3] - box_px[1], g.model_w, g.model_h)
        data, mime = encode(self._image((w, h)), self._fmt, self._quality)
        return Shot(data, mime, w, h)

    def frontmost_app(self) -> str | None:
        return "Finder"
