"""What drives the tools: the Brain interface and a scripted stand-in."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Callable, Mapping, Protocol, Sequence

from .usage import TaskUsage

Step = tuple[str, dict]


class BrainListener(Protocol):
    """Callbacks from a brain. All arrive on the agent loop."""

    def on_state(self, state: str) -> None: ...  # starting, idle, thinking, acting, stopped, error
    def on_text(self, text: str) -> None: ...
    def on_tool(self, name: str, args: dict) -> None: ...
    def on_done(self, ok: bool, summary: str | None) -> None: ...
    def on_error(self, message: str) -> None: ...
    def on_limit(self, kind: str | None, utilization: float | None, status: str) -> None: ...
    def on_usage(self, usage: TaskUsage) -> None: ...  # once per task, before on_done


class SessionError(RuntimeError):
    """This session can no longer be used. The text says why."""


class Brain(Protocol):
    busy: bool

    async def start(self) -> None: ...
    async def send(self, text: str) -> None: ...
    async def interrupt(self) -> None: ...
    async def stop(self) -> None: ...


class ScriptedBrain:
    """Runs a fixed list of tool calls per instruction. No model involved.

    Used by tests and by `spelunking --demo`, which checks the bar, overlay and
    mouse control on a new machine without spending any Claude usage.
    """

    def __init__(
        self,
        runner,
        listener: BrainListener,
        script: Mapping[str, Sequence[Step]] | Callable[[str], Sequence[Step]],
    ) -> None:
        self.runner = runner
        self.listener = listener
        self._script = script
        self._task: asyncio.Task | None = None
        self.busy = False
        self.failure: str | None = None
        self.results: list[tuple[str, dict]] = []

    async def start(self) -> None:
        self.listener.on_state("idle")

    def _steps(self, text: str) -> Sequence[Step]:
        if callable(self._script):
            return self._script(text)
        return self._script.get(text, ())

    async def send(self, text: str) -> None:
        await self.interrupt()
        self.busy = True
        self._task = asyncio.create_task(self._run(text))

    async def _run(self, text: str) -> None:
        self.listener.on_state("thinking")
        try:
            # As with Claude, an instruction arrives with a view of the screen.
            await self.runner.instruction_view()
            for name, args in self._steps(text):
                if name == "say":  # a caption, as Claude's own text would be
                    self.listener.on_text(str(args.get("text", "")))
                    continue
                self.listener.on_tool(name, args)
                self.listener.on_state("acting")
                result = await self.runner.call(name, dict(args))
                self.results.append((name, result))
                if result["is_error"] and self.runner.gate.killed:
                    break
        except asyncio.CancelledError:
            self.busy = False
            raise
        self.busy = False
        self.listener.on_done(True, None)
        self.listener.on_state("idle")

    async def wait(self) -> None:
        """Wait for the current instruction to finish."""
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def interrupt(self) -> None:
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self.busy = False

    async def stop(self) -> None:
        await self.interrupt()
