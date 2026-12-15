"""Owns the current Session and decides when one starts and ends.

A session starts with the first instruction, is reused for follow-ups so
Claude keeps the thread of the conversation, and is closed after it has sat
idle. Coroutines run on the agent loop. `hold`, `release`, `user_active` and
`kill` are safe from any thread: the interface and the event tap call them.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Awaitable, Callable

from .brain import Brain
from .config import Config
from .control import Controller
from .screen import Screen
from .session import Session, SessionListener
from .tools import OverlaySink, ToolRunner

BUSY_STATES = ("thinking", "acting")

BrainMaker = Callable[[Config, ToolRunner, SessionListener, str], Brain]


def display_state(brain_state: str, paused: bool, confirming: bool) -> str:
    """The state the interface shows, from what the brain and the gate report."""
    if brain_state in BUSY_STATES:
        if confirming:
            return "confirm"
        if paused:
            return "paused"
    return brain_state


class _Listener:
    """Passes everything through to the app's listener and keeps the manager informed."""

    def __init__(self, manager: "SessionManager", inner: SessionListener) -> None:
        self._manager = manager
        self._inner = inner

    def on_state(self, state: str) -> None:
        self._manager._note_state(state)
        self._inner.on_state(state)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


class SessionManager:
    def __init__(
        self,
        config: Config,
        controller: Controller,
        screen: Screen,
        overlay: OverlaySink,
        listener: SessionListener,
        make_brain: BrainMaker,
        *,
        opener: Callable[[str, str], None] | None = None,
        log: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        on_busy: Callable[[bool], None] | None = None,
    ) -> None:
        self.config = config
        self.controller = controller
        self.screen = screen
        self.overlay = overlay
        self.listener = _Listener(self, listener)
        self.session: Session | None = None
        self.state = "idle"
        self.last_used = clock()
        self._make_brain = make_brain
        self._opener = opener
        self._log = log or (lambda line: None)
        self._clock = clock
        self._sleep = sleep
        self._on_busy = on_busy or (lambda busy: None)
        self._lock = threading.Lock()
        self._holds: set[str] = set()
        self._busy = False
        self._config_changed = False
        self._start_lock: asyncio.Lock | None = None
        self._stops = 0

    # -- safe from any thread ---------------------------------------------

    def hold(self, reason: str) -> None:
        """Pause actions, for example while the bar has the keyboard."""
        with self._lock:
            self._holds.add(reason)
            session = self.session
        if session is not None:
            session.gate.hold(reason)

    def release(self, reason: str) -> None:
        with self._lock:
            self._holds.discard(reason)
            session = self.session
        if session is not None:
            session.gate.release(reason)

    def user_active(self) -> None:
        session = self.session
        if session is not None:
            session.gate.user_active()

    def kill(self) -> None:
        """Refuse every further action at once. Follow with `stop()` on the loop.

        An instruction that was already on its way but has not reached Claude
        is dropped too: see `stop_count`.
        """
        with self._lock:
            self._stops += 1
            session = self.session
        if session is not None:
            session.gate.kill()

    @property
    def stop_count(self) -> int:
        """How many times the user has stopped. Read it when an instruction is
        given and pass it to `submit`: a stop in between wins."""
        with self._lock:
            return self._stops

    @property
    def paused(self) -> bool:
        session = self.session
        return session is not None and session.gate.paused

    @property
    def confirming(self) -> bool:
        session = self.session
        return session is not None and session.confirm_pending

    @property
    def busy(self) -> bool:
        session = self.session
        return session is not None and bool(session.brain.busy)

    def set_config(self, config: Config) -> None:
        """New settings apply from the next instruction."""
        self.config = config
        self._config_changed = True

    # -- notes from the listener --------------------------------------------

    def _note_state(self, state: str) -> None:
        self.state = state
        busy = state in BUSY_STATES
        if busy != self._busy:
            self._busy = busy
            self._on_busy(busy)

    # -- on the agent loop --------------------------------------------------

    async def ensure(self) -> Session | None:
        """The current session, started if there is none. None when it cannot start.

        Starting takes a second or two. Callers that arrive meanwhile (an instruction
        typed right after the hotkey warmed a session up) wait for the same start.
        """
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            if self.session is not None:
                return self.session
            self._config_changed = False
            self.last_used = self._clock()  # a session being started is not idle
            config = self.config
            session = Session(
                config, self.controller, self.screen, self.overlay, self.listener,
                lambda runner, listener, prompt: self._make_brain(config, runner, listener, prompt),
                opener=self._opener, sleep=self._sleep, log=self._log,
            )
            with self._lock:
                for reason in self._holds:
                    session.gate.hold(reason)
                self.session = session
            try:
                await session.start()
            except Exception as exc:
                # The brain has already told the listener why.
                self._log(f"session could not start: {type(exc).__name__}: {exc}")
                await self._drop(session)
                return None
            self._log(f"session started ({config.model})")
            return session

    async def submit(self, text: str, source: str = "typed", stamp: int | None = None) -> bool:
        """Handle an instruction. False when it was not passed to Claude.

        `stamp` is `stop_count` as it was when the user gave the instruction.
        """
        if stamp is None:
            stamp = self.stop_count
        now = self._clock()
        session = self.session
        if session is not None:
            # A stop that is still in progress finishes first. Only then is it
            # known whether this session can take another instruction: one that
            # Claude Code would not let go of is over, and is replaced below.
            await session.stop_finished()
            session = self.session
        if session is not None and not session.brain.busy and (
            self._config_changed or getattr(session.brain, "failure", None)
        ):
            await self._drop(session)
        session = await self.ensure()
        if session is None:
            return False
        if self.stop_count != stamp:
            # Stopped after the instruction was given and before it reached Claude
            # (starting a session takes a second or two). The stop wins.
            self._log("instruction dropped: the user stopped before it was sent")
            self.listener.on_state("stopped")
            return False
        self.last_used = now
        try:
            sent = await session.submit(text, source)
        except Exception as exc:
            self._log(f"instruction failed: {type(exc).__name__}: {exc}")
            if not getattr(session.brain, "failure", None):
                self.listener.on_error(f"Spelunking could not pass that to Claude: {exc}")
                self.listener.on_state("error")
            await self._drop(session)
            return False
        self.last_used = self._clock()
        return sent is not False

    async def stop(self) -> None:
        session = self.session
        if session is not None:
            await session.stop()

    def answer(self, approved: bool, note: str = "") -> None:
        session = self.session
        if session is not None:
            session.answer_confirm(approved, note)

    async def reap(self, idle_s: float) -> None:
        """Close a session nobody has used for `idle_s` seconds."""
        session = self.session
        if session is None or session.brain.busy or session.confirm_pending:
            return
        if self._clock() - self.last_used >= idle_s:
            self._log("closing the idle session")
            await self._drop(session)

    async def close(self) -> None:
        await self._drop(self.session)

    async def _drop(self, session: Session | None) -> None:
        if session is None:
            return
        with self._lock:
            if self.session is session:
                self.session = None
        try:
            await session.close()
        except Exception as exc:
            self._log(f"closing the session failed: {type(exc).__name__}: {exc}")
        self._note_state("idle" if self.state in BUSY_STATES else self.state)
