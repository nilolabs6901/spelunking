"""The gate every tool call passes before it touches the Mac.

It refuses when the session was stopped, waits while the user is in control,
refuses actions after the user said no to a question, and refuses actions
planned against a view the user has since changed.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Awaitable, Callable

REFUSED_STOPPED = "Stopped by the user."
REFUSED_STALE = (
    "Not executed: your view of the screen is out of date. Either you have not looked yet, or "
    "the user took control or sent a new instruction. Take a new screenshot before acting."
)
REFUSED_BUSY = "The user is still in control. Stop and wait for them."
REFUSED_DENIED = (
    "The user said no. Leave everything exactly as it is. Say in one short sentence what you "
    "left open, then stop."
)

POLL_S = 0.05


class Refused(Exception):
    """A tool call was not carried out. `reason` is written for Claude."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Gate:
    """Thread-safe. State is set from the UI and event tap threads and read
    from the agent loop."""

    def __init__(
        self,
        idle_resume_s: float = 1.5,
        max_wait_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.idle_resume_s = idle_resume_s
        self.max_wait_s = max_wait_s
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._killed = False
        # Stale until Claude has been given a screenshot. Nothing acts on a view
        # that was never taken, or that predates the current instruction.
        self._stale = True
        # Set when the user answers a question with a plain no. Nothing acts
        # again until they give a new instruction or approve something.
        self._denied = False
        self._holds: set[str] = set()
        self._last_user: float | None = None
        self._activity = 0

    # -- state changes -----------------------------------------------------

    def kill(self) -> None:
        with self._lock:
            self._killed = True

    def reset(self) -> None:
        """Re-arm after a stop. Holds stay: they mirror live UI state and are
        released by whoever placed them. The view stays stale: what Claude saw
        before the stop is not a basis for acting now. A no stays a no."""
        with self._lock:
            self._killed = False
            self._stale = True
            self._activity += 1
            self._last_user = None

    def mark_stale(self) -> None:
        """Claude's view is out of date, for example because a new instruction
        arrived. A capture that began before this call does not make it fresh."""
        with self._lock:
            self._stale = True
            self._activity += 1

    def user_active(self) -> None:
        """The user touched the mouse or keyboard while Claude was working."""
        with self._lock:
            self._last_user = self._clock()
            self._stale = True
            self._activity += 1

    def hold(self, reason: str) -> None:
        """Pause until `release(reason)`. Holds are placed while Spelunking's own
        bar or a dialog has the user's attention, so the view goes stale too."""
        with self._lock:
            self._holds.add(reason)
            self._stale = True
            self._activity += 1

    def release(self, reason: str) -> None:
        with self._lock:
            self._holds.discard(reason)

    def deny(self) -> None:
        """The user said no and nothing else. Actions are refused from here on."""
        with self._lock:
            self._denied = True

    def clear_denial(self) -> None:
        """The user gave a new instruction or approved something."""
        with self._lock:
            self._denied = False

    def mark_fresh(self, seen: int | None = None) -> None:
        """Claude has just been given a current view of the screen.

        Pass the `activity_count` read before the capture. If the user has
        been active since, the view is already out of date and stays stale.
        """
        with self._lock:
            if seen is None or seen == self._activity:
                self._stale = False

    # -- queries -----------------------------------------------------------

    @property
    def killed(self) -> bool:
        with self._lock:
            return self._killed

    @property
    def stale(self) -> bool:
        with self._lock:
            return self._stale

    @property
    def denied(self) -> bool:
        with self._lock:
            return self._denied

    @property
    def activity_count(self) -> int:
        with self._lock:
            return self._activity

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused_locked()

    def _paused_locked(self) -> bool:
        if self._holds:
            return True
        if self._last_user is None:
            return False
        return self._clock() - self._last_user < self.idle_resume_s

    async def checkpoint(self, *, action: bool) -> None:
        """Wait out a pause, then raise Refused if the call must not run.

        `action` is True for calls that change the Mac. Those are also refused
        after a no, and while the view is stale. Calls that only look are not.
        """
        deadline = self._clock() + self.max_wait_s
        while True:
            with self._lock:
                killed = self._killed
                paused = self._paused_locked()
            if killed:
                raise Refused(REFUSED_STOPPED)
            if not paused:
                break
            if self._clock() >= deadline:
                raise Refused(REFUSED_BUSY)
            await self._sleep(POLL_S)
        if action and self.denied:
            raise Refused(REFUSED_DENIED)
        if action and self.stale:
            raise Refused(REFUSED_STALE)
