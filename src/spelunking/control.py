"""Mouse and keyboard control. Coordinates are logical points."""

from __future__ import annotations

from typing import Callable, Protocol

from .keys import KeyCombo


class Aborted(Exception):
    """A motion was cut short because the user took over or the session stopped."""


# What Claude is told while macOS secure keyboard entry is on.
SECURE_INPUT = (
    "Spelunking does not click or type while macOS secure keyboard entry is on: it could not see the "
    "user press Esc, and it never types passwords. That is the case while a password field has the "
    "keyboard, or while an app such as Terminal has Secure Keyboard Entry switched on and is in "
    "front. If an action was under way it was cut short. Look at the screenshot to see which it "
    "is. For a password field, tell the user to finish there or click out of it. Otherwise open "
    "the app the task needs with open_app, which is still allowed, then take a new screenshot."
)


class Controller(Protocol):
    # Checked during long motions. When it returns True the controller raises Aborted.
    should_abort: Callable[[], bool] | None
    # Pointer speed for the approach before a click or scroll ("slow", "normal", "fast", "instant").
    speed: str

    def blocked(self) -> str:
        """Why nothing may be clicked or typed right now, or "" when it may."""
        ...

    def position(self) -> tuple[float, float]: ...
    def move(self, x: float, y: float, speed: str) -> None: ...
    def click(self, x: float, y: float, button: str = "left", count: int = 1,
              mods: frozenset[str] = frozenset()) -> None: ...
    def drag(self, x0: float, y0: float, x1: float, y1: float, speed: str) -> None: ...
    def scroll(self, x: float, y: float, dx: int, dy: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def key(self, combo: KeyCombo, repeat: int = 1) -> None: ...
    def release_all(self) -> None: ...


class FakeController:
    """Records calls instead of touching anything. Used by tests and --demo."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.pos = (0.0, 0.0)
        self.speed = "normal"
        self.should_abort: Callable[[], bool] | None = None
        self.fail_on: str | None = None
        self.abort_on: str | None = None
        self.on_call: Callable[[str], None] | None = None
        self.block = ""

    def blocked(self) -> str:
        return self.block

    def _record(self, name: str, *args) -> None:
        if self.on_call:
            self.on_call(name)
        if self.fail_on == name:
            raise RuntimeError(f"fake {name} failure")
        if self.abort_on == name:
            raise Aborted()
        self.calls.append((name, *args))

    def position(self) -> tuple[float, float]:
        return self.pos

    def move(self, x: float, y: float, speed: str) -> None:
        self._record("move", x, y, speed)
        self.pos = (x, y)

    def click(self, x, y, button="left", count=1, mods=frozenset()) -> None:
        self._record("click", x, y, button, count, mods)
        self.pos = (x, y)

    def drag(self, x0, y0, x1, y1, speed) -> None:
        self._record("drag", x0, y0, x1, y1, speed)
        self.pos = (x1, y1)

    def scroll(self, x, y, dx, dy) -> None:
        self._record("scroll", x, y, dx, dy)
        self.pos = (x, y)

    def type_text(self, text: str) -> None:
        self._record("type_text", text)

    def key(self, combo: KeyCombo, repeat: int = 1) -> None:
        self._record("key", combo, repeat)

    def release_all(self) -> None:
        self.calls.append(("release_all",))
