"""The script behind `spelunking --demo`: a tour of the interface with a stand-in
screen and mouse. No model is involved and nothing on the Mac is touched."""

from __future__ import annotations

from .geometry import ScreenGeometry


def demo_steps(geometry: ScreenGeometry) -> list[tuple[str, dict]]:
    w, h = geometry.model_w, geometry.model_h
    x, y = w // 2, int(h * 0.4)
    return [
        ("say", {"text": "This is the demo. The mouse and the screen are stand-ins, "
                         "so nothing on your Mac is touched."}),
        ("screenshot", {}),
        ("wait", {"seconds": 3}),
        ("say", {"text": "I can point at things to show you where to look."}),
        ("annotate", {"shape": "circle", "x": x, "y": y, "radius": 44, "label": "Like this", "seconds": 9}),
        ("annotate", {"shape": "arrow", "x": max(8, x - 260), "y": min(h - 8, y + 170),
                      "x2": x - 50, "y2": y + 36, "seconds": 9}),
        ("wait", {"seconds": 3.5}),
        ("say", {"text": "A blue halo shows where I am about to click."}),
        ("click", {"x": x, "y": y}),
        ("type_text", {"text": "Hello from the demo"}),
        ("wait", {"seconds": 3}),
        ("say", {"text": "Before I send, delete or buy anything, I stop and ask."}),
        ("confirm", {"summary": "Send a pretend email? Nothing is sent either way."}),
        ("say", {"text": "That is the tour. Start spelunking without --demo to use it for real."}),
    ]
