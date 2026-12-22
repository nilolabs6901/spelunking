#!/usr/bin/env python3
"""Prepare a picture to be the orb.

    python3 scripts/make_orb.py PICTURE --circle X,Y,R [--out orb.png]

X,Y is the middle of the sphere in the picture and R its radius, in pixels.
Two files are written: the prepared picture, and a check picture with the
circle drawn on it. Look at the check picture: the circle should sit on the
sphere's rim all the way round. The picture should be painted on a dark
background, or already have transparency.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from spelunking.ui.orb_texture import circle_check, prepare  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare a picture to be the orb.")
    parser.add_argument("picture")
    parser.add_argument("--circle", required=True, metavar="X,Y,R",
                        help="the middle of the sphere and its radius, in pixels of the picture")
    parser.add_argument("--out", default="orb.png")
    args = parser.parse_args(argv)
    try:
        cx, cy, radius = (float(part) for part in args.circle.split(","))
    except ValueError:
        print("make_orb: --circle takes three numbers, for example --circle 960,540,380", file=sys.stderr)
        return 2
    if radius <= 0:
        print("make_orb: the radius must be above 0", file=sys.stderr)
        return 2
    try:
        picture = Image.open(args.picture)
        picture.load()
    except OSError as err:
        print(f"make_orb: cannot read {args.picture}: {err}", file=sys.stderr)
        return 2
    out = Path(args.out)
    check = out.with_name(f"{out.stem}-check.png")
    prepare(picture, cx, cy, radius).save(out)
    circle_check(picture, cx, cy, radius).save(check)
    print(f"Wrote {out}")
    print(f"Wrote {check}: the circle should sit on the sphere's rim all the way round.")
    print("Copy it to ~/.spelunking/orb.png and start Spelunking again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
