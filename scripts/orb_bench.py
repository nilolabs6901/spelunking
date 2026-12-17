#!/usr/bin/env python3
"""Time the orb: how long one frame takes to draw on this machine.

    python3 scripts/orb_bench.py [PICTURE] [--frames 300]

PICTURE is a prepared orb picture (see scripts/make_orb.py). Without one a flat
blue ball stands in, which costs the same to draw.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from spelunking.ui.orb_render import FRAME, MARGIN, Look, OrbRenderer  # noqa: E402
from spelunking.ui.orb_texture import load_texture  # noqa: E402


def ball(n: int = 256) -> np.ndarray:
    axis = ((np.arange(n, dtype=np.float32) + 0.5) / n * 2.0 - 1.0) * MARGIN
    x, y = np.meshgrid(axis, axis)
    alpha = (np.hypot(x, y) <= 1.0).astype(np.float32)
    return np.dstack([0.1 * alpha, 0.45 * alpha, 0.95 * alpha, alpha]).astype(np.float32)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time how long the orb takes to draw one frame.")
    parser.add_argument("picture", nargs="?", help="a prepared orb picture; a flat ball when left out")
    parser.add_argument("--frames", type=int, default=300)
    args = parser.parse_args(argv)
    texture = ball()
    if args.picture:
        texture, why = load_texture(Path(args.picture))
        if texture is None:
            print(f"orb_bench: {args.picture} cannot be the orb: {why or 'there is no such file'}", file=sys.stderr)
            return 2
    renderer = OrbRenderer(texture)
    look = Look()
    renderer.frame(1 / 30, look)
    start = time.perf_counter()
    for _ in range(max(1, args.frames)):
        renderer.frame(1 / 30, look)
    ms = (time.perf_counter() - start) / max(1, args.frames) * 1000.0
    print(f"{FRAME} by {FRAME}: {ms:.1f} ms a frame; at 20 a second that is {ms * 20 / 10:.0f}% of one core here")
    return 0


if __name__ == "__main__":
    sys.exit(main())
