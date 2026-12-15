"""The thread that runs the asyncio loop for sessions, the brain and the tools."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from typing import Callable, Coroutine


class AgentThread:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="spelunking-agent", daemon=True)
        self._thread.start()
        self._ready.wait(5.0)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self._ready.set()
        try:
            loop.run_forever()
            # Stopping: cancel whatever is left and let it unwind.
            pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            loop.close()

    def submit(self, coro: Coroutine) -> concurrent.futures.Future:
        """Schedule a coroutine on the agent loop from any thread."""
        loop = self.loop
        if not self.running or loop is None or loop.is_closed():
            coro.close()
            raise RuntimeError("the agent thread is not running")
        return asyncio.run_coroutine_threadsafe(coro, loop)

    def call(self, fn: Callable, *args) -> None:
        """Run a plain function on the agent loop. Ignored once stopped."""
        loop = self.loop
        if not self.running or loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    def stop(self, timeout: float = 5.0) -> None:
        loop, thread = self.loop, self._thread
        if thread is None or loop is None:
            return
        if thread.is_alive():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
            thread.join(timeout)
        self._thread = None
