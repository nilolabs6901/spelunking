"""Decides what raw input events mean.

The event tap feeds every key and mouse event here. Events Spelunking posted
itself are ignored. The user's own input can pause the agent, stop it (Esc
twice) or toggle the bar (hotkey, which also counts as taking over).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

from .keys import KeyCombo


@dataclass(frozen=True)
class RawEvent:
    kind: str  # "key_down", "mouse_move", "mouse_down", "scroll"
    synthetic: bool
    t: float
    key: str | None = None
    mods: frozenset[str] = frozenset()
    dx: float = 0.0
    dy: float = 0.0
    repeat: bool = False  # a key held down long enough to auto-repeat


# The fn flag rides along on arrow and function keys, so it never decides a match.
_IGNORED_MODS = frozenset({"fn"})


class InputArbiter:
    def __init__(
        self,
        hotkey: KeyCombo,
        *,
        on_user_activity: Callable[[], None],
        on_kill: Callable[[], None],
        on_hotkey: Callable[[], None],
        esc_window_s: float = 1.0,
        move_threshold: float = 6.0,
        move_window_s: float = 0.3,
    ) -> None:
        self._hotkey = hotkey
        self._on_user_activity = on_user_activity
        self._on_kill = on_kill
        self._on_hotkey = on_hotkey
        self.esc_window_s = esc_window_s
        self.move_threshold = move_threshold
        self.move_window_s = move_window_s
        self._lock = threading.Lock()
        self._acting = False
        self._last_esc: float | None = None
        self._moved = 0.0
        self._last_move: float | None = None
        self._pointer_touch: float | None = None

    @property
    def last_pointer_touch(self) -> float | None:
        """When the user last moved or clicked the mouse while Spelunking worked."""
        with self._lock:
            return self._pointer_touch

    def set_acting(self, acting: bool) -> None:
        with self._lock:
            self._acting = acting
            self._moved = 0.0

    def set_hotkey(self, hotkey: KeyCombo) -> None:
        with self._lock:
            self._hotkey = hotkey

    def feed(self, ev: RawEvent) -> None:
        if ev.synthetic:
            return
        callback = None
        first = None  # runs before `callback`
        with self._lock:
            if ev.kind == "key_down":
                mods = ev.mods - _IGNORED_MODS
                is_hotkey = ev.key == self._hotkey.key and mods == self._hotkey.mods - _IGNORED_MODS
                if ev.repeat:
                    # Holding a key is still the user typing, but it is never a
                    # second press: it must not toggle the bar or stop the task.
                    if self._acting and not is_hotkey:
                        callback = self._on_user_activity
                elif is_hotkey:
                    self._last_esc = None
                    if self._acting:
                        # The bar is about to take the keyboard: stop typing first.
                        first = self._on_user_activity
                    callback = self._on_hotkey
                elif ev.key == "escape":
                    # Whatever modifiers are down: a stuck one must not disarm the stop.
                    last = self._last_esc
                    if last is not None and 0 <= ev.t - last <= self.esc_window_s:
                        self._last_esc = None
                        callback = self._on_kill
                    else:
                        self._last_esc = ev.t
                        if self._acting:
                            callback = self._on_user_activity
                else:
                    self._last_esc = None
                    if self._acting:
                        callback = self._on_user_activity
            elif ev.kind in ("mouse_down", "scroll"):
                if self._acting:
                    if ev.kind == "mouse_down":
                        self._pointer_touch = ev.t
                    callback = self._on_user_activity
            elif ev.kind == "mouse_move":
                if self._last_move is None or ev.t - self._last_move > self.move_window_s:
                    self._moved = 0.0
                self._last_move = ev.t
                self._moved += abs(ev.dx) + abs(ev.dy)
                if self._acting and self._moved >= self.move_threshold:
                    self._moved = 0.0
                    self._pointer_touch = ev.t
                    callback = self._on_user_activity
        if first is not None:
            first()
        if callback is not None:
            callback()
