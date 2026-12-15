"""Mouse and keyboard through Quartz events. Coordinates are logical points.

Every event comes from one event source that stamps it with MAGIC, so the
event tap can tell Spelunking's input from the user's.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable

import Quartz

from ..control import SECURE_INPUT, Aborted
from ..keys import KeyCombo, chunk_text, keycode_for
from ..speed import move_duration, path
from . import perms

MAGIC = 0x5350454C  # "SPEL"

# One wheel click, as Claude counts them, is three lines, like a mouse wheel notch.
LINES_PER_CLICK = 3
MAX_CLICKS_PER_SCROLL_EVENT = 5

HOVER_S = 0.05
CLICK_HOLD_S = 0.06
MULTI_CLICK_GAP_S = 0.08
DRAG_HOLD_S = 0.1
KEY_GAP_S = 0.012
KEY_HOLD_S = 0.03
REPEAT_GAP_S = 0.03
TYPE_GAP_S = 0.012
SCROLL_GAP_S = 0.015

_FLAG = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}
_MOD_MASK = _FLAG["cmd"] | _FLAG["shift"] | _FLAG["alt"] | _FLAG["ctrl"]
# Modifier keys in the order they are pressed. fn only sets its flag: pressing
# the real key can open the emoji picker or start dictation.
_MOD_KEYS = (("ctrl", 59), ("alt", 58), ("shift", 56), ("cmd", 55))
_BUTTONS = {
    "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp,
             Quartz.kCGEventLeftMouseDragged, Quartz.kCGMouseButtonLeft),
    "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp,
              Quartz.kCGEventRightMouseDragged, Quartz.kCGMouseButtonRight),
    "middle": (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp,
               Quartz.kCGEventOtherMouseDragged, Quartz.kCGMouseButtonCenter),
}

_source = None
_source_lock = threading.Lock()


def event_source():
    """The shared source for everything Spelunking posts."""
    global _source
    with _source_lock:
        if _source is None:
            source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
            if source is not None:
                Quartz.CGEventSourceSetUserData(source, MAGIC)
                # macOS may hold back real keys and mouse movement for a moment
                # after a posted event. Never: the user's Esc must always arrive.
                Quartz.CGEventSourceSetLocalEventsSuppressionInterval(source, 0.0)
            _source = source
        return _source


def flags_for(mods) -> int:
    flags = 0
    for mod in mods:
        flags |= _FLAG[mod]
    return flags


def _stamp(event, flags: int):
    """Tag an event as Spelunking's and give it exactly the wanted modifiers.

    Other flags are kept: arrow keys, for one, carry flags of their own.
    Modifiers the user happens to be holding are dropped.
    """
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MAGIC)
    Quartz.CGEventSetFlags(event, (Quartz.CGEventGetFlags(event) & ~_MOD_MASK) | flags)
    return event


def build_key_events(combo: KeyCombo) -> list:
    """Events for one press of a key or shortcut: modifiers down, key down,
    key up, modifiers up in reverse."""
    source = event_source()
    code = keycode_for(combo.key)
    fn = _FLAG["fn"] if "fn" in combo.mods else 0
    pressed = [(name, key) for name, key in _MOD_KEYS if name in combo.mods]
    events = []
    held = 0
    for name, key in pressed:
        held |= _FLAG[name]
        events.append(_stamp(Quartz.CGEventCreateKeyboardEvent(source, key, True), held))
    events.append(_stamp(Quartz.CGEventCreateKeyboardEvent(source, code, True), held | fn))
    events.append(_stamp(Quartz.CGEventCreateKeyboardEvent(source, code, False), held | fn))
    for name, key in reversed(pressed):
        held &= ~_FLAG[name]
        events.append(_stamp(Quartz.CGEventCreateKeyboardEvent(source, key, False), held))
    return events


def build_text_events(chunk: str) -> list:
    """Key down and key up that type `chunk` (at most 20 UTF-16 units) as text."""
    source = event_source()
    units = len(chunk.encode("utf-16-le")) // 2
    events = []
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(source, 0, down)
        Quartz.CGEventKeyboardSetUnicodeString(event, units, chunk)
        events.append(_stamp(event, 0))
    return events


def _mouse_event(kind: int, x: float, y: float, button: int, flags: int = 0):
    return _stamp(Quartz.CGEventCreateMouseEvent(event_source(), kind, (x, y), button), flags)


def build_click_events(x: float, y: float, button: str = "left", count: int = 1,
                       mods=frozenset()) -> list:
    """Down and up for each click of a single, double or triple click."""
    down, up, _, number = _BUTTONS[button]
    flags = flags_for(mods)
    events = []
    for n in range(1, count + 1):
        for kind in (down, up):
            event = _mouse_event(kind, x, y, number, flags)
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, n)
            events.append(event)
    return events


def build_scroll_event(dx: int, dy: int):
    """dy is positive up and dx positive right, in wheel clicks."""
    event = Quartz.CGEventCreateScrollWheelEvent(
        event_source(), Quartz.kCGScrollEventUnitLine, 2,
        int(dy) * LINES_PER_CLICK,
        -int(dx) * LINES_PER_CLICK,  # Quartz counts the horizontal axis positive to the left
    )
    return _stamp(event, 0)


def _post_to_system(event) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _split(total: int, limit: int) -> list[int]:
    """Break a signed count into pieces no larger than `limit`."""
    sign = 1 if total >= 0 else -1
    left = abs(total)
    pieces = []
    while left > 0:
        piece = min(limit, left)
        pieces.append(sign * piece)
        left -= piece
    return pieces


class QuartzController:
    """Implements spelunking.control.Controller."""

    def __init__(self, post: Callable | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.should_abort: Callable[[], bool] | None = None
        self.speed = "normal"
        self._post = post or _post_to_system
        self._sleep = sleep
        self._lock = threading.Lock()
        self._held_buttons: set[str] = set()
        self._held_mods: list[int] = []

    # -- helpers -------------------------------------------------------------

    def _check(self) -> None:
        if self.should_abort is not None and self.should_abort():
            raise Aborted()

    def blocked(self) -> str:
        """Why nothing may be clicked or typed right now, or "" when it may."""
        return SECURE_INPUT if perms.secure_input_on() else ""

    def position(self) -> tuple[float, float]:
        point = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return (float(point.x), float(point.y))

    def _glide(self, x0: float, y0: float, x1: float, y1: float, speed: str, kind: int) -> None:
        duration = move_duration(math.hypot(x1 - x0, y1 - y0), speed)
        points = path(x0, y0, x1, y1, duration)
        step = duration / len(points)
        for x, y in points:
            self._check()
            self._post(_mouse_event(kind, x, y, Quartz.kCGMouseButtonLeft))
            if step > 0:
                self._sleep(step)

    def _approach(self, x: float, y: float, speed: str) -> None:
        x0, y0 = self.position()
        self._glide(x0, y0, x, y, speed, Quartz.kCGEventMouseMoved)
        self._check()
        self._sleep(HOVER_S)

    def _press(self, button: str, event) -> None:
        with self._lock:
            self._held_buttons.add(button)
        self._post(event)

    def _lift(self, button: str, event=None) -> None:
        """Release a button if it is still held. Safe to call twice."""
        with self._lock:
            if button not in self._held_buttons:
                return
            self._held_buttons.discard(button)
        if event is None:
            _, up, _, number = _BUTTONS[button]
            event = _mouse_event(up, *self.position(), number)
        self._post(event)

    # -- mouse ---------------------------------------------------------------

    def move(self, x: float, y: float, speed: str) -> None:
        x0, y0 = self.position()
        self._glide(x0, y0, x, y, speed, Quartz.kCGEventMouseMoved)

    def click(self, x: float, y: float, button: str = "left", count: int = 1,
              mods: frozenset[str] = frozenset()) -> None:
        self._approach(x, y, self.speed)
        events = build_click_events(x, y, button, count, mods)
        for n in range(count):
            if n:
                self._check()
                self._sleep(MULTI_CLICK_GAP_S)
            self._press(button, events[2 * n])
            try:
                self._sleep(CLICK_HOLD_S)
            finally:
                self._lift(button, events[2 * n + 1])

    def drag(self, x0: float, y0: float, x1: float, y1: float, speed: str) -> None:
        down, up, dragged, number = _BUTTONS["left"]
        self._approach(x0, y0, speed)
        # Apps ignore a drag that jumps to its end, so the drag itself is never rushed.
        drag_speed = speed if speed == "slow" else "normal"
        self._press("left", _mouse_event(down, x0, y0, number))
        try:
            self._sleep(DRAG_HOLD_S)
            self._glide(x0, y0, x1, y1, drag_speed, dragged)
            self._sleep(DRAG_HOLD_S)
        except BaseException:
            self._lift("left")
            raise
        self._lift("left", _mouse_event(up, x1, y1, number))

    def scroll(self, x: float, y: float, dx: int, dy: int) -> None:
        self._approach(x, y, self.speed)
        steps_x = _split(int(dx), MAX_CLICKS_PER_SCROLL_EVENT)
        steps_y = _split(int(dy), MAX_CLICKS_PER_SCROLL_EVENT)
        for i in range(max(len(steps_x), len(steps_y))):
            if i:
                self._check()
                self._sleep(SCROLL_GAP_S)
            self._post(build_scroll_event(
                steps_x[i] if i < len(steps_x) else 0,
                steps_y[i] if i < len(steps_y) else 0,
            ))

    # -- keyboard ------------------------------------------------------------

    def _tap_key(self, combo: KeyCombo) -> None:
        events = build_key_events(combo)
        mods = (len(events) - 2) // 2
        try:
            for event in events[:mods]:
                with self._lock:
                    self._held_mods.append(
                        Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode))
                self._post(event)
                self._sleep(KEY_GAP_S)
            try:
                self._post(events[mods])
                self._sleep(KEY_HOLD_S)
            finally:
                self._post(events[mods + 1])
        finally:
            for event in events[mods + 2:]:
                code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                with self._lock:
                    if code not in self._held_mods:
                        continue
                    self._held_mods.remove(code)
                self._post(event)

    def type_text(self, text: str) -> None:
        for what, value in chunk_text(text):
            self._check()
            if what == "text":
                for event in build_text_events(value):
                    self._post(event)
            else:
                self._tap_key(KeyCombo(frozenset(), value))
            self._sleep(TYPE_GAP_S)

    def key(self, combo: KeyCombo, repeat: int = 1) -> None:
        for n in range(repeat):
            self._check()
            if n:
                self._sleep(REPEAT_GAP_S)
            self._tap_key(combo)

    def release_all(self) -> None:
        """Let go of anything held. Called when a task is stopped or fails."""
        with self._lock:
            buttons = list(self._held_buttons)
            mods = list(self._held_mods)
            self._held_buttons.clear()
            self._held_mods.clear()
        for button in buttons:
            _, up, _, number = _BUTTONS[button]
            self._post(_mouse_event(up, *self.position(), number))
        for code in reversed(mods):
            self._post(_stamp(Quartz.CGEventCreateKeyboardEvent(event_source(), code, False), 0))
