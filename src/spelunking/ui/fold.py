"""When the text field shows.

With the orb on screen the bar is only there while it is needed: while the
field has the keyboard or holds text, while Spelunking is doing something or
asking, while a notice is up, and for a few seconds after the last of those.
"""

from __future__ import annotations

from typing import Callable

FOLD_AFTER_S = 6.0
_RESTING = ("idle", "stopped")


class Fold:
    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._last_held = float("-inf")
        self._dismissed = False

    def wanted(self, *, focused: bool, has_text: bool, state: str, notice: bool) -> bool:
        """Whether the text field should show now."""
        if not focused:
            self._dismissed = False
        # After Esc the keyboard takes a moment to leave the field. That moment must not reopen it.
        typing = focused and not self._dismissed
        if typing or has_text or notice or state not in _RESTING:
            self._last_held = self._clock()
            return True
        return self._clock() - self._last_held < FOLD_AFTER_S

    def nudge(self) -> None:
        """Count from now, as if it had just been in use. Used at the start, and when the
        field is asked for: the keyboard can take longer to arrive than the next look."""
        self._last_held = self._clock()
        self._dismissed = False

    def dismiss(self) -> None:
        """Fold at once. It comes back when it is needed again."""
        self._last_held = float("-inf")
        self._dismissed = True
