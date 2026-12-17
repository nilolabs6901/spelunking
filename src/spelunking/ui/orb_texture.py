"""Pictures for the orb: prepare one from a picture, load a prepared one, or draw one.

A prepared picture is a square PNG with transparency: the sphere in the middle,
its rim at 1 / MARGIN of the half side, the wisps around it fading out before
the edge. `prepare` makes one from a picture painted on a dark background.
`builtin_texture` draws one from nothing, for when there is no picture.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .orb_render import MARGIN, _tile, smoothstep

PREPARED = 512
MIN_SIDE = 128
MAX_SIDE = 4096
WORK_SIDE = 2 * PREPARED   # plenty for an orb this size; a larger picture is made smaller first
_MARK = "#FF3B81"


def _has_transparency(picture: Image.Image) -> bool:
    if picture.mode not in ("RGBA", "LA", "PA") and "transparency" not in picture.info:
        return False
    return picture.convert("RGBA").getchannel("A").getextrema()[0] < 255


def _cut(picture: Image.Image, cx: float, cy: float, radius: float, side: int, mode: str) -> Image.Image:
    half = MARGIN * radius
    box = tuple(int(round(v)) for v in (cx - half, cy - half, cx + half, cy + half))
    return picture.convert(mode).crop(box).resize((side, side), Image.LANCZOS)  # outside the picture is empty


def prepare(picture: Image.Image, cx: float, cy: float, radius: float, side: int = PREPARED) -> Image.Image:
    """The picture cut to a square around the sphere at (cx, cy), with transparency.

    Inside the rim the picture stays solid. Outside it, brightness becomes
    transparency, the faint haze of the backdrop is dropped, and the edge fades
    out. A picture that already has transparency is only cut and resized.
    """
    if _has_transparency(picture):
        return _cut(picture, cx, cy, radius, side, "RGBA")
    rgb = np.asarray(_cut(picture, cx, cy, radius, side, "RGB"), dtype=np.float32) / 255.0
    axis = ((np.arange(side, dtype=np.float32) + 0.5) / side * 2.0 - 1.0) * MARGIN
    x, y = np.meshgrid(axis, axis)
    r = np.hypot(x, y)
    lum = rgb.max(axis=2)
    inside = smoothstep(1.035, 0.975, r)
    fade = smoothstep(MARGIN, MARGIN - 0.34, r)
    keep = inside + (1.0 - inside) * smoothstep(0.07, 0.24, lum)
    color = rgb * (fade * keep)[..., None]
    wisp = smoothstep(0.10, 0.55, lum) * fade * keep
    alpha = wisp * (1.0 - inside) + np.maximum(wisp, 0.94) * inside
    alpha = np.maximum(alpha, color.max(axis=2))
    straight = np.where(alpha[..., None] > 0.0, color / np.maximum(alpha[..., None], 1e-6), 0.0)
    pixels = np.clip(np.dstack([straight, alpha]) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(pixels, "RGBA")


def circle_check(picture: Image.Image, cx: float, cy: float, radius: float) -> Image.Image:
    """A copy of the picture with the circle and the cut square drawn on it, to check the fit by eye."""
    out = picture.convert("RGB")
    draw = ImageDraw.Draw(out)
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=_MARK, width=3)
    half = MARGIN * radius
    draw.rectangle([cx - half, cy - half, cx + half, cy + half], outline=_MARK, width=3)
    return out


def load_texture(path: Path) -> tuple[np.ndarray | None, str]:
    """A prepared picture as a texture for the renderer: (texture, "").

    (None, why) when the file cannot be the orb, in words that finish the
    sentence "The picture cannot be the orb: ...". (None, "") when there is no file.
    """
    path = Path(path)
    if not path.is_file():
        return None, ""
    try:
        with Image.open(path) as picture:
            width, height = picture.size
            if width != height:
                return None, "it is not square"
            if width > MAX_SIDE:
                return None, f"it is larger than {MAX_SIDE} px"
            if width < MIN_SIDE:
                return None, f"it is smaller than {MIN_SIDE} px"
            if not _has_transparency(picture):
                return None, "it has no transparency"
            picture = picture.convert("RGBA")
            if width > WORK_SIDE:
                picture = picture.resize((WORK_SIDE, WORK_SIDE), Image.LANCZOS)
            rgba = np.asarray(picture, dtype=np.float32) / 255.0
    except Exception:
        # A damaged file fails in more ways than one library documents: a broken
        # chunk is a SyntaxError, an odd format a NotImplementedError. None of
        # them may stop the app from starting.
        return None, "it is not a picture this app can read"
    alpha = rgba[..., 3:4]
    return np.ascontiguousarray(np.concatenate([rgba[..., :3] * alpha, alpha], axis=2)), ""


# The built-in orb: a glass ball, teal to violet, with pale bands and a thin corona.
_TEAL = np.array([0.02, 0.35, 0.45], dtype=np.float32)
_VIOLET = np.array([0.45, 0.25, 0.95], dtype=np.float32)
_BAND = np.array([0.92, 0.97, 1.0], dtype=np.float32)
_LIMB = np.array([0.62, 0.95, 1.0], dtype=np.float32)
_CORONA = np.array([0.55, 0.80, 1.0], dtype=np.float32)


def _sample(tile: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """A seamless tile read at (u, v), one tile per unit, smoothly between its pixels."""
    n = tile.shape[0]
    fu, fv = (u % 1.0) * n, (v % 1.0) * n
    iu, iv = np.floor(fu).astype(np.intp), np.floor(fv).astype(np.intp)
    tu, tv = (fu - iu).astype(np.float32), (fv - iv).astype(np.float32)
    iu, iv = iu % n, iv % n
    ju, jv = (iu + 1) % n, (iv + 1) % n
    top = tile[iv, iu] * (1.0 - tu) + tile[iv, ju] * tu
    bottom = tile[jv, iu] * (1.0 - tu) + tile[jv, ju] * tu
    return top * (1.0 - tv) + bottom * tv


def _ridged(noise: np.ndarray) -> np.ndarray:
    """Thin bright lines where the noise crosses its middle."""
    return (1.0 - np.abs(2.0 * noise - 1.0)) ** 3


def builtin_texture(side: int = PREPARED, seed: int = 11) -> np.ndarray:
    """The orb drawn by code: a texture for the renderer, the same for the same seed."""
    axis = ((np.arange(side, dtype=np.float32) + 0.5) / side * 2.0 - 1.0) * MARGIN
    x, y = np.meshgrid(axis, axis)
    r = np.hypot(x, y)
    angle = np.arctan2(y, x)
    low, bands, wisps = _tile(4, seed), _tile(9, seed + 1), _tile(12, seed + 2)

    # The body: darker in the middle and bright at the limb, as a ball of glass is.
    mix = smoothstep(0.30, 0.70, _sample(low, x * 0.30 + 0.5, y * 0.30 + 0.5))
    body = (_TEAL + (_VIOLET - _TEAL) * mix[..., None]) * (0.25 + 0.75 * np.minimum(r, 1.0) ** 2)[..., None] * 1.5
    # Pale bands, twisted round the middle so they curve like weather on a planet.
    twist = 1.9 * (1.0 - np.minimum(r, 1.0))
    bx = x * np.cos(twist) - y * np.sin(twist)
    by = x * np.sin(twist) + y * np.cos(twist)
    band = _ridged(_sample(bands, bx * 0.42 + 0.5, by * 0.42 + 0.5))
    body = body + _BAND * (0.6 * band)[..., None]
    body = body + _LIMB * np.exp(-(((r - 0.97) / 0.03) ** 2))[..., None]
    inside = smoothstep(1.0 + 1.5 * MARGIN / side, 1.0 - 1.5 * MARGIN / side, r)

    # The corona: streaks four times as long along the radius as they are wide,
    # gone by one and a half radii.
    streak = _ridged(_sample(wisps, angle / (2.0 * np.pi) * 6.0, r * 0.19))
    glow = streak * smoothstep(1.5, 1.0, r) * 0.8
    alpha = inside + (1.0 - inside) * glow
    color = body * inside[..., None] + _CORONA * ((1.0 - inside) * glow)[..., None]
    color = np.minimum(np.clip(color, 0.0, 1.0), alpha[..., None])
    return np.ascontiguousarray(np.dstack([color, alpha]).astype(np.float32))
