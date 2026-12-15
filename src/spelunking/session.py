"""One activation of Spelunking: a gate, the tools and a brain.

Everything here runs on the agent loop. The interface talks to it through
the UI bridge.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Protocol

from .brain import Brain, BrainListener, SessionError
from .config import Config
from .control import Controller
from .gate import Gate
from .prompts import build_system_prompt
from .screen import Screen
from .tools import OverlaySink, ToolRunner
from .voice.phrases import clean_transcript, is_plain_no, is_stop_phrase, parse_yes_no


class SessionListener(BrainListener, Protocol):
    def on_confirm(self, summary: str) -> None: ...
    def on_confirm_done(self) -> None: ...
    def on_heard(self, text: str) -> None: ...


BrainFactory = Callable[[ToolRunner, SessionListener, str], Brain]


class Session:
    def __init__(
        self,
        config: Config,
        controller: Controller,
        screen: Screen,
        overlay: OverlaySink,
        listener: SessionListener,
        brain_factory: BrainFactory,
        opener: Callable[[str, str], None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.controller = controller
        self.listener = listener
        self.gate = Gate(idle_resume_s=config.idle_resume_s)
        self.runner = ToolRunner(
            controller, screen, self.gate, overlay, self, config, opener=opener, sleep=sleep, log=log
        )
        prompt = build_system_prompt(screen.geometry(), config.custom_instructions)
        self.brain = brain_factory(self.runner, listener, prompt)
        self._confirm: asyncio.Future | None = None
        self._log = log or (lambda line: None)
        self._stops = 0  # how many times a stop was asked for
        self._stopping: list[asyncio.Event] = []  # one for each stop still in progress

    async def start(self) -> None:
        await self.brain.start()

    async def submit(self, text: str, source: str = "typed") -> bool:
        """Handle something the user typed or said.

        False when it was an instruction that a later stop kept from being sent.
        """
        cleaned = clean_transcript(text) if source == "voice" else (text or "").strip()
        if not cleaned:
            return True
        if source == "voice":
            self.listener.on_heard(cleaned)
        pending = self._confirm is not None and not self._confirm.done()
        if pending and is_plain_no(cleaned):
            # A plain no ("no", "cancel", "never mind") turns the question down.
            # Nothing more is done until the next instruction.
            self.answer_confirm(False)
            return True
        if is_stop_phrase(cleaned):
            await self.stop()
            return True
        if pending:
            if parse_yes_no(cleaned) is True:
                self.answer_confirm(True)
                return True
            # Anything else is not a yes: turn it down and pass on what was said.
            self.answer_confirm(False, f'The user said instead: "{cleaned}"')
        elif self.gate.denied and is_plain_no(cleaned):
            # A no said again after a no, with no question left to answer. It
            # is not a new instruction: passed on as one, it would lift the
            # block the first no put on every action.
            return True
        # A stop that is still in progress finishes first. Until Claude has let
        # go of the stopped task, opening the gate again would let that task
        # act, and "stopped" would be reported on top of the new instruction.
        stops = self._stops
        await self.stop_finished()
        if self._stops != stops:
            # Stopped again while this waited. That stop came after it and wins.
            self._log("instruction dropped: the user stopped before it was sent")
            return False
        failure = getattr(self.brain, "failure", None)
        if failure:
            # This session is over, and its gate stays shut for good.
            raise SessionError(failure)
        if self.gate.killed:
            self.gate.reset()
        # A new instruction lifts the block that an earlier no put on actions.
        self.gate.clear_denial()
        # The screen may have changed since Claude last looked, and the user may
        # have been using the Mac in between. Whatever runs first must look again.
        self.gate.mark_stale()
        await self.brain.send(cleaned)
        return True

    # -- confirmation (the Confirmer the tools call) ------------------------

    async def ask(self, summary: str) -> tuple[bool, str]:
        if self.gate.killed:
            return (False, "The user stopped the task.")
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._confirm = future
        self.listener.on_confirm(summary)
        try:
            return await future
        finally:
            if self._confirm is future:
                self._confirm = None
            if future.cancelled() or not future.done():
                # Nobody answered: the session failed or was closed while the
                # question was showing. Take it down so no dead buttons are left.
                self.listener.on_confirm_done()

    @property
    def confirm_pending(self) -> bool:
        return self._confirm is not None and not self._confirm.done()

    def answer_confirm(self, approved: bool, note: str = "") -> None:
        """Resolve a pending confirmation. Harmless when none is pending."""
        future = self._confirm
        if future is None or future.done():
            return
        future.set_result((bool(approved), note))
        self.listener.on_confirm_done()

    # -- stopping -------------------------------------------------------------

    async def stop(self) -> None:
        """Stop now: refuse further actions, halt the brain, let go of the mouse.

        The stop is in progress until Claude has let go of the task. No new
        instruction starts before that: see `submit`.
        """
        self._stops += 1
        done = asyncio.Event()
        self._stopping.append(done)
        self.gate.kill()
        self.answer_confirm(False, "The user stopped the task.")
        try:
            await self.brain.interrupt()
        finally:
            try:
                self.controller.release_all()
                self.listener.on_state("stopped")
            finally:
                self._stopping.remove(done)
                done.set()

    async def stop_finished(self) -> None:
        """Wait until no stop is in progress."""
        while self._stopping:
            await self._stopping[0].wait()

    async def close(self) -> None:
        self.gate.kill()
        self.answer_confirm(False, "The user stopped the task.")
        try:
            await self.brain.stop()
        finally:
            self.controller.release_all()
