"""Shared test helpers."""

from __future__ import annotations

import asyncio


def run(coro):
    return asyncio.run(coro)


class FakeClock:
    """A clock the test advances. `sleep` advances it and runs optional hooks."""

    def __init__(self) -> None:
        self.t = 100.0
        self.sleeps = 0
        self.on_sleep = None

    def __call__(self) -> float:
        return self.t

    async def sleep(self, dt: float) -> None:
        self.t += dt
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep(self)
        await asyncio.sleep(0)
