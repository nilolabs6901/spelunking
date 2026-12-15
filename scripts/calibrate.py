"""Pointing accuracy check. Sends one small task through Claude Code.

    .venv/bin/python scripts/calibrate.py [fast|smart]

Claude is shown a made-up 1280x720 picture with four colored targets and asked
to click each one. The mouse is a stand-in that only records where the clicks
would land, so nothing on the Mac is touched and no real screen content is
used. It reports how far each click was from the center of its target. It uses
a little Claude usage.
"""

from __future__ import annotations

import asyncio
import math
import os
import sys
import tempfile
from pathlib import Path

from claude_agent_sdk import ClaudeSDKClient
from claude_agent_sdk.types import AssistantMessage, ResultMessage, SystemMessage

from spelunking.claude_cli import find_claude
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.gate import Gate
from spelunking.geometry import ScreenGeometry
from spelunking.policy import OpenPolicy
from spelunking.prompts import build_system_prompt
from spelunking.screen import FakeScreen
from spelunking.sdk_brain import NO_CLAUDE_CODE, build_options
from spelunking.tools import NullOverlay, ToolRunner

TARGETS = {"red": (200, 150), "blue": (1080, 120), "green": (640, 400), "orange": (980, 600)}
COLORS = {"red": (220, 38, 38), "blue": (37, 99, 235), "green": (22, 163, 74), "orange": (234, 138, 0)}
LIMIT_PX = 12.0


class TargetScreen(FakeScreen):
    """A white page with a few grey blocks and four colored discs."""

    def _image(self, size):
        from PIL import Image, ImageDraw

        g = self._geometry
        image = Image.new("RGB", (g.model_w, g.model_h), (250, 250, 250))
        draw = ImageDraw.Draw(image)
        for box in ((60, 300, 420, 360), (60, 400, 420, 460), (720, 260, 1220, 300), (100, 560, 700, 660)):
            draw.rounded_rectangle(box, radius=8, fill=(228, 228, 231))
        for name, (x, y) in TARGETS.items():
            draw.ellipse((x - 14, y - 14, x + 14, y + 14), fill=COLORS[name])
        return image if tuple(size) == image.size else image.resize(size)


class _NoConfirm:
    async def ask(self, summary: str):
        return (False, "This is a test.")


async def main() -> int:
    config = Config(model_tier=sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("fast", "smart") else "fast")
    policy = OpenPolicy()
    cli = find_claude(config.claude_path)
    if cli is None:
        print(NO_CLAUDE_CODE)
        return 1
    policy.before_start(os.environ, cli, print)
    geometry = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    controller = FakeController()
    runner = ToolRunner(controller, TargetScreen(geometry), Gate(), NullOverlay(), _NoConfirm(), config,
                        opener=lambda kind, value: None, sleep=lambda s: asyncio.sleep(0))
    order = list(TARGETS)
    ok = True
    with tempfile.TemporaryDirectory() as cwd:
        options = build_options(config, runner, build_system_prompt(geometry), Path(cwd), cli_path=cli)
        client = ClaudeSDKClient(options=options)
        await client.connect()
        try:
            await client.query(
                "Take a screenshot. It shows four colored discs: red, blue, green and orange. "
                f"Click the center of each one once, in this order: {', '.join(order)}. Then say done."
            )
            async for message in client.receive_messages():
                if isinstance(message, SystemMessage) and message.subtype == "init":
                    policy.on_init(message.data)
                    print(f"model: {message.data.get('model')}")
                    print(f"billing: {policy.billing_label()}")
                elif isinstance(message, AssistantMessage) and message.error:
                    print(f"FAIL  assistant error: {message.error}")
                    ok = False
                elif isinstance(message, ResultMessage):
                    print(f"result: turns={message.num_turns} ms={message.duration_ms} is_error={message.is_error}")
                    ok = ok and not message.is_error
                    break
        finally:
            await client.disconnect()

    clicks = [call for call in controller.calls if call[0] == "click"]
    print(f"clicks: {len(clicks)} of {len(order)}")
    if len(clicks) != len(order):
        ok = False
    for name, call in zip(order, clicks):
        x, y = geometry.to_model(call[1], call[2])
        tx, ty = TARGETS[name]
        error = math.hypot(x - tx, y - ty)
        good = error <= LIMIT_PX
        ok = ok and good
        print(f"{'ok  ' if good else 'FAIL'}  {name:<7} target ({tx}, {ty}) clicked ({x}, {y}) off by {error:.1f} px")
    print("ok    every click landed within 12 px" if ok else "FAIL  pointing was not accurate enough")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
