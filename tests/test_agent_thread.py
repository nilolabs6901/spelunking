import asyncio
import threading

import pytest

from spelunking.agent_thread import AgentThread


def test_agent_thread_runs_coroutines_and_stops():
    agent = AgentThread()
    agent.start()

    async def where():
        await asyncio.sleep(0)
        return threading.current_thread().name

    assert agent.submit(where()).result(2) == "spelunking-agent"
    assert agent.running
    agent.stop()
    assert not agent.running


def test_submit_after_stop_is_refused_without_leaking_the_coroutine():
    agent = AgentThread()
    agent.start()
    agent.stop()

    async def never():
        return 1

    coro = never()
    with pytest.raises(RuntimeError):
        agent.submit(coro)
    assert coro.cr_frame is None  # closed, so Python does not warn that it was never awaited


def test_stop_cancels_what_is_still_running():
    agent = AgentThread()
    agent.start()
    started, cancelled = threading.Event(), threading.Event()

    async def forever():
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    agent.submit(forever())
    assert started.wait(2)
    agent.stop()
    assert cancelled.is_set()


def test_call_runs_a_plain_function_on_the_loop():
    agent = AgentThread()
    agent.start()
    seen, done = [], threading.Event()
    agent.call(lambda: (seen.append(threading.current_thread().name), done.set()))
    assert done.wait(2)
    agent.stop()
    assert seen == ["spelunking-agent"]
    agent.call(lambda: seen.append("late"))  # ignored once stopped
    assert seen == ["spelunking-agent"]
