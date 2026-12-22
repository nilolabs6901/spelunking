#!/usr/bin/env python3
"""Stills of the orb in each state, on a dark and on a bright background, as one picture.

    python3 scripts/orb_stills.py [PICTURE] --out sheet.png

PICTURE is a prepared orb picture (see scripts/make_orb.py). Without one the
built-in orb is drawn. Each state is shown at two and a half times its size on
both backgrounds, and the idle orb once more at the size it has on screen.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from spelunking.ui.orb import look_for  # noqa: E402
from spelunking.ui.orb_render import FRAME, OrbRenderer  # noqa: E402
from spelunking.ui.orb_texture import builtin_texture, load_texture  # noqa: E402

STATES = (("idle", "idle"), ("thinking", "thinking"), ("confirm", "asking"), ("paused", "paused"), ("error", "error"))
DARK, BRIGHT = (16, 18, 26), (238, 240, 244)
BIG = int(FRAME * 2.5)
PAD, HEAD = 24, 56
SETTLE_FRAMES = 45


def still(texture: np.ndarray, state: str, size: int) -> np.ndarray:
    """The orb in a state once it has settled into it: premultiplied RGBA, 0 to 255."""
    renderer = OrbRenderer(texture, size=size)
    look = look_for(state)
    frame = renderer.frame(1 / 30, look)
    for _ in range(SETTLE_FRAMES):
        frame = renderer.frame(1 / 30, look)
    return frame


def over(frame: np.ndarray, background: tuple[int, int, int]) -> Image.Image:
    rgb = frame[..., :3].astype(np.float32)
    alpha = frame[..., 3:4].astype(np.float32) / 255.0
    out = rgb + np.array(background, dtype=np.float32) * (1.0 - alpha)
    return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), "RGB")


def sheet(texture: np.ndarray) -> Image.Image:
    cell = BIG + PAD
    width = PAD + len(STATES) * cell + FRAME + 2 * PAD
    height = HEAD + 2 * cell + PAD
    page = Image.new("RGB", (width, height), DARK)
    draw = ImageDraw.Draw(page)
    draw.rectangle([0, HEAD + cell, width, height], fill=BRIGHT)
    font = ImageFont.load_default(size=24)
    for column, (state, label) in enumerate(STATES):
        frame = still(texture, state, BIG)
        left = PAD + column * cell
        draw.text((left + BIG // 2, HEAD // 2), label, fill=(200, 206, 220), font=font, anchor="mm")
        page.paste(over(frame, DARK), (left, HEAD))
        page.paste(over(frame, BRIGHT), (left, HEAD + cell + PAD // 2))
    small = still(texture, "idle", FRAME)
    left = PAD + len(STATES) * cell + PAD // 2
    draw.text((left + FRAME // 2, HEAD // 2), "real size", fill=(200, 206, 220), font=font, anchor="mm")
    page.paste(over(small, DARK), (left, HEAD + (BIG - FRAME) // 2))
    page.paste(over(small, BRIGHT), (left, HEAD + cell + PAD // 2 + (BIG - FRAME) // 2))
    return page


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw the orb in each state on a dark and a bright background.")
    parser.add_argument("picture", nargs="?", help="a prepared orb picture; the built-in orb when left out")
    parser.add_argument("--out", required=True, help="where to write the PNG")
    args = parser.parse_args(argv)
    if args.picture:
        texture, why = load_texture(Path(args.picture))
        if texture is None:
            print(f"orb_stills: {args.picture} cannot be the orb: {why or 'there is no such file'}", file=sys.stderr)
            return 2
    else:
        texture = builtin_texture()
    sheet(texture).save(args.out)
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
