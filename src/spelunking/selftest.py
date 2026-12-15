"""`spelunking --selftest`: a live check of the parts only a real Mac can prove.

It takes one screenshot (kept in memory, never saved), moves the pointer in a
small square and back, then asks you to move the mouse and to press Esc twice.
It does not click, type or scroll, and it does not contact Claude.
"""

from __future__ import annotations

import sys
import time
from typing import Callable

from .arbiter import InputArbiter, RawEvent
from .config import DEFAULT_HOTKEY, Config
from .control import Controller
from .keys import parse_combo
from .messages import WHERE_TO_GRANT, permissions_message
from .screen import Screen

SIDE = 80.0
WAIT_S = 12.0


class _Watch(InputArbiter):
    """An arbiter that counts what the event tap reports."""

    def __init__(self) -> None:
        self.own = 0
        self.user = 0
        self.kills = 0
        super().__init__(parse_combo(DEFAULT_HOTKEY), on_user_activity=self._user,
                         on_kill=self._kill, on_hotkey=lambda: None)
        self.set_acting(True)

    def _user(self) -> None:
        self.user += 1

    def _kill(self) -> None:
        self.kills += 1

    def feed(self, ev: RawEvent) -> None:
        if ev.synthetic:
            self.own += 1
        super().feed(ev)

    def reset(self) -> None:
        self.own = self.user = self.kills = 0


def run_selftest(
    controller: Controller,
    screen: Screen,
    make_tap: Callable[[InputArbiter], object],
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wait_s: float = WAIT_S,
) -> int:
    failures = 0

    def ok(message: str) -> None:
        out(f"ok    {message}")

    def fail(message: str) -> None:
        nonlocal failures
        failures += 1
        out(f"FAIL  {message}")

    def wait_for(happened: Callable[[], bool]) -> bool:
        deadline = clock() + wait_s
        while clock() < deadline:
            if happened():
                return True
            sleep(0.1)
        return happened()

    watch = _Watch()
    tap = make_tap(watch)
    if not tap.start():
        fail("Spelunking cannot watch your input, so it could not yield to you or see Esc. "
             f"Turn on Accessibility (or Input Monitoring) in {WHERE_TO_GRANT}, then run this again.")
        return 1
    ok("Watching the mouse and keyboard.")
    try:
        try:
            shot = screen.capture()
            geo = screen.geometry()
            ok(f"Screenshot taken: {shot.width}x{shot.height} of a {geo.logical_w}x{geo.logical_h} display.")
        except Exception as err:
            fail(f"Screenshot: {err}")

        out("Moving the pointer in a small square. Hands off the mouse for two seconds.")
        sleep(1.0)
        watch.reset()
        geo = screen.geometry()
        x, y = controller.position()
        dx = SIDE if x + SIDE <= geo.logical_w - 1 else -SIDE
        dy = SIDE if y + SIDE <= geo.logical_h - 1 else -SIDE
        try:
            for px, py in ((x + dx, y), (x + dx, y + dy), (x, y + dy), (x, y)):
                controller.move(px, py, "slow")
        except Exception as err:
            fail(f"Moving the pointer: {err}")
        sleep(0.5)
        if watch.user:
            fail("Spelunking could not tell its own input from yours. It would pause itself after "
                 "every action. Report this: it needs a fix in mac/input.py or mac/tap.py.")
        elif not watch.own:
            fail(f"The pointer did not move. Turn on Accessibility in {WHERE_TO_GRANT}.")
        else:
            ok("Pointer moved, and Spelunking recognized the movement as its own.")

        watch.reset()
        out("Now move the mouse yourself.")
        if wait_for(lambda: watch.user > 0):
            ok("Saw you take over. Spelunking yields when you do this.")
        else:
            fail(f"No movement from you was seen in {int(wait_s)} seconds.")

        watch.reset()
        out("Now press Esc twice, quickly.")
        if wait_for(lambda: watch.kills > 0):
            ok("Esc twice stops Spelunking.")
        else:
            fail(f"Esc twice was not seen in {int(wait_s)} seconds.")
    finally:
        tap.stop()
    out("")
    if failures:
        out(f"{failures} problem{'' if failures == 1 else 's'}. Spelunking should not be used for real tasks until these pass.")
    else:
        out("All good. Spelunking can see the screen, move the pointer, and yield to you.")
    return 1 if failures else 0


def main(config: Config) -> int:
    if sys.platform != "darwin":
        print("spelunking --selftest needs a Mac.")
        return 1
    from .mac import perms
    from .mac.capture import QuartzScreen
    from .mac.input import QuartzController
    from .mac.tap import EventTap

    missing = perms.missing()
    if missing:
        perms.request(missing)
        print(permissions_message(missing))
        return 1
    return run_selftest(QuartzController(), QuartzScreen(config), EventTap)
