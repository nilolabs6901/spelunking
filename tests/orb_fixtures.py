"""A made-up orb for tests. No real picture is ever used in a test."""

from __future__ import annotations

import numpy as np


def disc_texture(n: int = 128) -> np.ndarray:
    """A made-up orb: a blue ball with a white core and eight spokes of wisp."""
    axis = ((np.arange(n, dtype=np.float32) + 0.5) / n * 2.0 - 1.0) * 1.62
    x, y = np.meshgrid(axis, axis)
    r, theta = np.hypot(x, y), np.arctan2(y, x)
    color = np.zeros((n, n, 3), np.float32)
    alpha = np.zeros((n, n), np.float32)
    color[r <= 1.0], alpha[r <= 1.0] = (0.10, 0.45, 0.95), 1.0
    color[r < 0.35] = (1.0, 1.0, 1.0)
    wisp = (r > 1.0) & (r < 1.4) & (np.cos(8 * theta) > 0.7)
    color[wisp], alpha[wisp] = (0.2, 0.7, 1.0), 0.8
    return np.dstack([color * alpha[..., None], alpha]).astype(np.float32)


def write_orb(path, side: int = 256) -> None:
    """The made-up orb as a prepared picture file: a PNG with straight transparency."""
    from PIL import Image

    tex = disc_texture(side)
    alpha = tex[..., 3:4]
    straight = np.where(alpha > 0.0, tex[..., :3] / np.maximum(alpha, 1e-6), 0.0)
    pixels = np.clip(np.dstack([straight, alpha[..., 0]]) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(pixels, "RGBA").save(path)


def damage_png(path) -> None:
    """Break a PNG the way a bad download does: the picture data stops halfway and junk follows."""
    import struct
    import zlib
    from pathlib import Path

    raw = Path(path).read_bytes()
    at = raw.index(b"IDAT")
    length = struct.unpack(">I", raw[at - 4:at])[0]
    half = raw[at + 4:at + 4 + length // 2]
    chunk = struct.pack(">I", len(half)) + b"IDAT" + half + struct.pack(">I", zlib.crc32(b"IDAT" + half))
    Path(path).write_bytes(raw[:at - 4] + chunk + b"\x00\x00\x00\x10\x00\x01\x02\x03" + b"junk" * 8)
