"""Stand-ins for Claude Code, shared by the tests that run the real brain."""

from __future__ import annotations

import asyncio
import threading
import time

from claude_agent_sdk.types import ResultMessage, SystemMessage


class FakeClient:
    def __init__(self, options=None):
        self.options = options
        self.queue = asyncio.Queue()
        self.queries = []  # a string as it was sent, a prepared message as a list
        self.handled = 0  # messages the pump has finished with
        self.interrupts = 0
        self.connected = False
        self.disconnected = False
        self.fail_receive = None

    async def connect(self):
        self.connected = True

    async def query(self, prompt):
        if isinstance(prompt, str):
            self.queries.append(prompt)
        else:
            self.queries.append([message async for message in prompt])

    @property
    def texts(self):
        """The instruction text of each query, however it was sent."""
        return [q if isinstance(q, str) else q[0]["message"]["content"][0]["text"] for q in self.queries]

    async def interrupt(self):
        self.interrupts += 1

    async def receive_messages(self):
        while True:
            msg = await self.queue.get()
            if msg is None:
                return
            if isinstance(msg, Exception):
                raise msg
            yield msg
            self.handled += 1  # the pump came back for the next one

    async def disconnect(self):
        self.disconnected = True
        await self.queue.put(None)


def init(source="none"):
    return SystemMessage(subtype="init", data={"apiKeySource": source, "model": "claude-haiku-5-5",
                                               "tools": ["mcp__spelunking__click"]})


def result(subtype="success", is_error=False, terminal_reason=None, cost=None, tokens=None, usage=None):
    if usage is None and tokens is not None:
        usage = {"input_tokens": tokens, "output_tokens": 0}
    return ResultMessage(subtype=subtype, duration_ms=1, duration_api_ms=1, is_error=is_error,
                         num_turns=1, session_id="s", terminal_reason=terminal_reason,
                         total_cost_usd=cost, usage=usage)


def hold_captures(screen):
    """Make every capture wait until `release` is set. Returns (started, release)."""
    started, release = threading.Event(), threading.Event()
    real = screen.capture

    def capture():
        started.set()
        assert release.wait(5), "the test never released the capture"
        return real()

    screen.capture = capture
    return started, release


async def until(event, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not event.is_set():
        assert time.monotonic() < deadline, "the capture never started"
        await asyncio.sleep(0.002)
