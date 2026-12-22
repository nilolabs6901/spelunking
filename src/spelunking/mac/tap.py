"""A listen-only event tap that feeds the InputArbiter.

It watches key presses, mouse movement, clicks and scrolling. It never
changes or swallows an event. Events stamped with MAGIC are Spelunking's own.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import Quartz

from ..arbiter import InputArbiter, RawEvent, modifier_event
from ..keys import key_for_keycode
from . import perms
from .input import MAGIC

_KINDS = {
    Quartz.kCGEventKeyDown: "key_down",
    Quartz.kCGEventMouseMoved: "mouse_move",
    Quartz.kCGEventLeftMouseDragged: "mouse_move",
    Quartz.kCGEventRightMouseDragged: "mouse_move",
    Quartz.kCGEventOtherMouseDragged: "mouse_move",
    Quartz.kCGEventLeftMouseDown: "mouse_down",
    Quartz.kCGEventRightMouseDown: "mouse_down",
    Quartz.kCGEventOtherMouseDown: "mouse_down",
    Quartz.kCGEventScrollWheel: "scroll",
}

# Modifier keys pressed on their own never count as the user taking over: they
# are not worth pausing for, and Spelunking's own shortcuts produce them too. They
# are watched only so that one of them can be held to talk (arbiter.modifier_event).
EVENT_MASK = Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged)
for _kind in _KINDS:
    EVENT_MASK |= Quartz.CGEventMaskBit(_kind)

# fn is not reported. Arrow and function keys carry it without anyone holding it.
_MODS = (
    ("cmd", Quartz.kCGEventFlagMaskCommand),
    ("shift", Quartz.kCGEventFlagMaskShift),
    ("alt", Quartz.kCGEventFlagMaskAlternate),
    ("ctrl", Quartz.kCGEventFlagMaskControl),
)
_DISABLED = (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput)


def raw_event(kind: int, keycode: int, flags: int, user_data: int, autorepeat: int,
              dx: float, dy: float, t: float) -> RawEvent | None:
    """Translate the fields of a Quartz event. None for types Spelunking ignores."""
    synthetic = user_data == MAGIC
    if kind == Quartz.kCGEventFlagsChanged:
        return modifier_event(int(keycode), int(flags), synthetic, t)
    name = _KINDS.get(kind)
    if name is None:
        return None
    if name == "key_down":
        mods = frozenset(mod for mod, mask in _MODS if flags & mask)
        return RawEvent(name, synthetic, t, key=key_for_keycode(int(keycode)), mods=mods,
                        repeat=bool(autorepeat))
    if name == "mouse_move":
        return RawEvent(name, synthetic, t, dx=float(dx), dy=float(dy))
    return RawEvent(name, synthetic, t)


class EventTap:
    def __init__(self, arbiter: InputArbiter, log: Callable[[str], None] | None = None) -> None:
        self._arbiter = arbiter
        self._log = log or (lambda line: None)
        self.available = False
        self._thread: threading.Thread | None = None
        self._loop = None
        self._tap = None
        self._ready = threading.Event()

    def start(self) -> bool:
        """Start watching. False when macOS does not allow it.

        Without permission no tap is attempted, because the attempt itself
        makes macOS show a prompt. Asking is perms.request_input_monitoring.
        """
        if self._thread is not None and self._thread.is_alive():
            return self.available
        if not perms.input_monitoring_allowed():
            return False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="spelunking-tap", daemon=True)
        self._thread.start()
        self._ready.wait(3.0)
        return self.available

    def watching(self) -> bool:
        """True while the tap is running and macOS has it switched on.

        macOS switches a tap off when it falls behind. The callback switches it
        back on, and so does this, in case that notice never arrived.
        """
        tap = self._tap
        if not self.available or tap is None:
            return False
        try:
            if Quartz.CGEventTapIsEnabled(tap):
                return True
            Quartz.CGEventTapEnable(tap, True)
            return bool(Quartz.CGEventTapIsEnabled(tap))
        except Exception as exc:
            self._log(f"event tap check failed: {type(exc).__name__}: {exc}")
            return False

    def stop(self) -> None:
        loop, thread = self._loop, self._thread
        if loop is not None:
            Quartz.CFRunLoopStop(loop)
        if thread is not None and thread is not threading.current_thread():
            thread.join(2.0)
        self._thread = None
        self._loop = None
        self.available = False

    def _run(self) -> None:
        tap = None
        try:
            tap = Quartz.CGEventTapCreate(
                Quartz.kCGSessionEventTap,
                Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionListenOnly,
                EVENT_MASK,
                self._callback,
                None,
            )
            if tap is not None:
                source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
                self._loop = Quartz.CFRunLoopGetCurrent()
                Quartz.CFRunLoopAddSource(self._loop, source, Quartz.kCFRunLoopCommonModes)
                Quartz.CGEventTapEnable(tap, True)
                self._tap = tap
                self.available = True
        except Exception as exc:
            self._log(f"event tap could not start: {type(exc).__name__}: {exc}")
            self.available = False
        finally:
            self._ready.set()
        if not self.available:
            return
        try:
            Quartz.CFRunLoopRun()
        finally:
            self.available = False
            self._tap = None
            try:
                Quartz.CGEventTapEnable(tap, False)
                Quartz.CFMachPortInvalidate(tap)
            except Exception as exc:
                self._log(f"event tap cleanup failed: {exc}")

    def _callback(self, proxy, kind, event, refcon):
        try:
            if kind in _DISABLED:
                # macOS switches a tap off when it falls behind. Switch it back on.
                if self._tap is not None:
                    Quartz.CGEventTapEnable(self._tap, True)
                return event
            field = Quartz.CGEventGetIntegerValueField
            raw = raw_event(
                kind,
                field(event, Quartz.kCGKeyboardEventKeycode),
                Quartz.CGEventGetFlags(event),
                field(event, Quartz.kCGEventSourceUserData),
                field(event, Quartz.kCGKeyboardEventAutorepeat),
                field(event, Quartz.kCGMouseEventDeltaX),
                field(event, Quartz.kCGMouseEventDeltaY),
                time.monotonic(),
            )
            if raw is not None:
                self._arbiter.feed(raw)
        except Exception as exc:  # the tap must survive anything a listener does
            self._log(f"event tap callback failed: {type(exc).__name__}: {exc}")
        return event
