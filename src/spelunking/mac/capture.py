"""Screen capture through Core Graphics. Main display only.

Screenshots are held in memory, encoded and handed to Claude. Nothing is
written to disk.
"""

from __future__ import annotations

from typing import Callable, Iterable

import Quartz

from ..config import Config
from ..geometry import ScreenGeometry
from ..screen import Shot, encode, fit_size
from . import perms, windows

backend_name = "coregraphics"

NO_PERMISSION = (
    "Screen Recording is off for the app Spelunking was started from. Turn it on in System "
    "Settings, Privacy & Security, Screen & System Audio Recording, then start Spelunking again."
)

_srgb = None


def _colorspace():
    global _srgb
    if _srgb is None:
        _srgb = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    return _srgb


def display_geometry(max_w: int = 1280, max_pixels: int = 1_000_000) -> ScreenGeometry:
    """Sizes of the main display: points, native pixels and the screenshot Claude gets."""
    display = Quartz.CGMainDisplayID()
    bounds = Quartz.CGDisplayBounds(display)
    logical_w, logical_h = int(bounds.size.width), int(bounds.size.height)
    pixel_w, pixel_h = logical_w, logical_h
    mode = Quartz.CGDisplayCopyDisplayMode(display)
    if mode is not None:
        pixel_w = max(logical_w, int(Quartz.CGDisplayModeGetPixelWidth(mode)))
        pixel_h = max(logical_h, int(Quartz.CGDisplayModeGetPixelHeight(mode)))
    return ScreenGeometry.fit(logical_w, logical_h, pixel_w, pixel_h, max_w, max_pixels)


def onscreen_window_ids() -> list[int]:
    """Ids of the windows on screen, front to back."""
    info = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []
    return [int(window[Quartz.kCGWindowNumber]) for window in info]


def pick_relative_window(onscreen: list[int], exclude: Iterable[int]) -> int | None:
    """The backmost of Spelunking's windows that is on screen.

    Capturing everything below it leaves all of Spelunking's windows out, since
    they float above every other window.
    """
    ours = {int(i) for i in exclude}
    for window in reversed(onscreen):
        if window in ours:
            return window
    return None


def image_to_pil(cg_image, size: tuple[int, int]):
    """Draw a CGImage at `size` into an RGB Pillow image."""
    from PIL import Image

    width, height = int(size[0]), int(size[1])
    buffer = bytearray(width * height * 4)
    context = Quartz.CGBitmapContextCreate(
        buffer, width, height, 8, width * 4, _colorspace(), Quartz.kCGImageAlphaNoneSkipLast)
    if context is None:
        raise RuntimeError("Could not create a bitmap for the screenshot.")
    Quartz.CGContextSetInterpolationQuality(context, Quartz.kCGInterpolationHigh)
    Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, width, height), cg_image)
    image = Image.frombuffer("RGBX", (width, height), bytes(buffer), "raw", "RGBX", width * 4, 1)
    del context
    return image.convert("RGB")


class QuartzScreen:
    """Implements spelunking.screen.Screen."""

    def __init__(self, config: Config, exclude_window_ids: Callable[[], Iterable[int]] = lambda: []) -> None:
        self._config = config
        self._exclude = exclude_window_ids

    def geometry(self) -> ScreenGeometry:
        return display_geometry(self._config.screenshot_max_width, self._config.screenshot_max_pixels)

    def _grab(self, rect, resolution: int):
        if not perms.screen_capture_allowed():
            raise RuntimeError(NO_PERMISSION)
        relative = None
        ours = [i for i in self._exclude() if i]
        if ours:
            relative = pick_relative_window(onscreen_window_ids(), ours)
        if relative is None:
            option, window = Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID
        else:
            option, window = Quartz.kCGWindowListOptionOnScreenBelowWindow, relative
        image = Quartz.CGWindowListCreateImage(rect, option, window, resolution)
        if image is None or Quartz.CGImageGetWidth(image) < 1 or Quartz.CGImageGetHeight(image) < 1:
            raise RuntimeError("macOS returned no image for the screen capture.")
        return image

    def _shot(self, image, size: tuple[int, int]) -> Shot:
        data, mime = encode(image_to_pil(image, size), self._config.screenshot_format,
                            self._config.jpeg_quality)
        return Shot(data, mime, size[0], size[1])

    def capture(self) -> Shot:
        geo = self.geometry()
        rect = Quartz.CGRectMake(0, 0, geo.logical_w, geo.logical_h)
        image = self._grab(rect, Quartz.kCGWindowImageNominalResolution)
        return self._shot(image, (geo.model_w, geo.model_h))

    def capture_region(self, box_px: tuple[int, int, int, int]) -> Shot:
        geo = self.geometry()
        left, top, right, bottom = box_px
        fx = geo.pixel_w / geo.logical_w
        fy = geo.pixel_h / geo.logical_h
        rect = Quartz.CGRectMake(left / fx, top / fy, (right - left) / fx, (bottom - top) / fy)
        image = self._grab(rect, Quartz.kCGWindowImageBestResolution)
        return self._shot(image, fit_size(right - left, bottom - top, geo.model_w, geo.model_h))

    def frontmost_app(self) -> str | None:
        front = windows.frontmost_app()
        return front[1] if front else None
