"""A stop followed at once by a new instruction.

The real manager, session and brain work together here, over a stand-in for
Claude Code and with the input watcher wired the way the app wires it. Each
part passed its own tests while the three together let a new instruction
start before the stop had finished, so these tests run them together.
"""

import asyncio
import time

from claude_agent_sdk.types import AssistantMessage, ToolUseBlock

import spelunking.sdk_brain as sdk_brain
from fakes import FakePolicy, RecordingListener, RecordingOverlay
from helpers import run
from sdk_fakes import FakeClient, hold_captures, init, result, until
from spelunking.arbiter import InputArbiter, RawEvent
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.geometry import ScreenGeometry
from spelunking.keys import parse_combo
from spelunking.manager import SessionManager
from spelunking.screen import FakeScreen
from spelunking.sdk_brain import STOP_IGNORED, AgentSdkBrain

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)
STOPPED_TURN = {"subtype": "error_during_execution", "is_error": True}


def action():
    return AssistantMessage(content=[ToolUseBlock(id="t", name="mcp__spelunking__click", input={})], model="m")


async def eventually(condition, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        await asyncio.sleep(0.005)


class Stack:
    """A real SessionManager, Session and AgentSdkBrain. Each session that is
    started gets a stand-in client of its own, in `clients`."""

    def __init__(self):
        self.listener = RecordingListener()
        self.clients = []
        self.log = []
        self.ctl = FakeController()
        self.screen = FakeScreen(GEO)
        self.watching = []  # what the input watcher was told: True while a task runs
        self.manager = SessionManager(
            Config(settle_scale=0.0), self.ctl, self.screen, RecordingOverlay(), self.listener,
            self._make_brain, opener=lambda kind, value: None, log=self.log.append,
            on_busy=self._on_busy,
        )
        self.arbiter = InputArbiter(parse_combo("ctrl+alt+space"), on_user_activity=self.manager.user_active,
                                    on_kill=lambda: None, on_hotkey=lambda: None)

    def _on_busy(self, busy):
        self.watching.append(busy)
        self.arbiter.set_acting(busy)

    def _make_brain(self, config, runner, listener, prompt):
        def factory(options):
            self.clients.append(FakeClient(options))
            return self.clients[-1]

        return AgentSdkBrain(config, runner, listener, prompt, policy=FakePolicy(),
                             client_factory=factory, environ={"PATH": "/usr/bin"}, log=self.log.append)

    @property
    def client(self):
        return self.clients[-1]

    @property
    def session(self):
        return self.manager.session

    async def feed(self, *messages):
        """Hand messages to the newest session's pump and wait until it has dealt with them."""
        client = self.client
        before = client.handled
        for message in messages:
            await client.queue.put(message)
        await eventually(lambda: client.handled - before >= len(messages))
        for _ in range(8):
            await asyncio.sleep(0)

    async def running_task(self, text="delete the folder"):
        """Start a task and take it as far as its first action."""
        await self.manager.submit(text)
        await self.feed(init(), action())

    def press_stop(self):
        """What the Stop button and Esc twice do."""
        self.manager.kill()
        return asyncio.create_task(self.manager.stop())

    def user_uses_the_mouse(self):
        now = time.monotonic()
        for i in range(30):
            self.arbiter.feed(RawEvent("mouse_move", False, now + i * 0.01, dx=10.0, dy=0.0))
        self.arbiter.feed(RawEvent("mouse_down", False, now + 0.4))


def test_an_instruction_given_while_a_stop_is_in_progress_starts_after_the_stop():
    stack = Stack()

    async def go():
        await stack.running_task()
        gate = stack.session.gate
        stop = stack.press_stop()
        await asyncio.sleep(0.01)  # the stop is now waiting for Claude Code to let go
        following = asyncio.create_task(stack.manager.submit("open Safari"))
        await asyncio.sleep(0.05)
        # The stopped task has not ended, so nothing is re-armed and nothing new has started.
        assert gate.killed and stack.client.texts == ["delete the folder"]
        await stack.feed(result(**STOPPED_TURN))
        await asyncio.wait_for(stop, 2)
        assert await asyncio.wait_for(following, 2) is True
        await eventually(lambda: len(stack.client.texts) == 2)

    run(go())
    assert stack.client.texts == ["delete the folder", "open Safari"]
    assert not isinstance(stack.client.queries[-1], str), "the new instruction goes out with a picture"
    assert stack.listener.states[-2:] == ["stopped", "thinking"]
    assert stack.manager.state == "thinking" and stack.watching[-1] is True
    assert stack.listener.errors == [] and len(stack.clients) == 1


def test_after_a_stop_and_a_new_instruction_the_users_own_input_still_counts():
    stack = Stack()

    async def go():
        await stack.running_task()
        stop = stack.press_stop()
        await asyncio.sleep(0.01)
        following = asyncio.create_task(stack.manager.submit("open Safari"))
        await asyncio.sleep(0.01)
        await stack.feed(result(**STOPPED_TURN))
        await asyncio.wait_for(asyncio.gather(stop, following), 2)
        await eventually(lambda: len(stack.client.texts) == 2)
        # Claude is thinking about the new instruction, with the picture it was
        # sent. Meanwhile the user drags the mouse and clicks.
        stack.user_uses_the_mouse()
        return await asyncio.wait_for(
            stack.session.runner.call("click", {"x": 100, "y": 100, "observe": False}), 2)

    reply = run(go())
    assert reply["is_error"] and "out of date" in reply["content"][0]["text"]
    assert not [call for call in stack.ctl.calls if call[0] == "click"]


def test_a_stop_during_the_capture_then_a_new_instruction_ends_with_the_new_one_running():
    stack = Stack()

    async def go():
        await stack.manager.ensure()
        started, release = hold_captures(stack.screen)
        first = asyncio.create_task(stack.manager.submit("delete the folder"))
        await until(started)
        stop = stack.press_stop()
        await asyncio.sleep(0.01)
        following = asyncio.create_task(stack.manager.submit("open Safari"))
        await asyncio.sleep(0.01)
        release.set()
        await asyncio.wait_for(asyncio.gather(first, stop, following), 3)
        await eventually(lambda: stack.client.texts == ["open Safari"])

    run(go())
    assert stack.client.texts == ["open Safari"], "the stopped instruction never went out"
    assert stack.listener.states[-2:] == ["stopped", "thinking"]
    assert stack.manager.state == "thinking" and stack.watching[-1] is True


def test_an_instruction_given_between_two_stops_never_goes_out():
    stack = Stack()

    async def go():
        await stack.running_task()
        first = stack.press_stop()
        await asyncio.sleep(0.01)
        following = asyncio.create_task(stack.manager.submit("open Safari"))
        await asyncio.sleep(0.01)
        second = stack.press_stop()  # pressed after the instruction was given: it wins
        await asyncio.sleep(0.01)
        await stack.feed(result(**STOPPED_TURN))
        await asyncio.wait_for(asyncio.gather(first, second), 2)
        return await asyncio.wait_for(following, 2)

    assert run(go()) is False
    assert stack.client.texts == ["delete the folder"]
    assert stack.manager.state == "stopped" and stack.session.gate.killed
    assert stack.watching[-1] is False


def test_a_stop_that_claude_code_ignores_ends_the_session(monkeypatch):
    monkeypatch.setattr(sdk_brain, "INTERRUPT_WAIT_S", 0.05)
    stack = Stack()

    async def go():
        await stack.running_task()
        old, old_client = stack.session, stack.client
        stack.manager.kill()
        await asyncio.wait_for(stack.manager.stop(), 2)  # no answer ever comes from Claude Code
        assert old.brain.failure == STOP_IGNORED and old.gate.killed and old_client.disconnected
        assert stack.manager.state == "stopped" and stack.watching[-1] is False
        await asyncio.wait_for(stack.manager.submit("open Safari"), 2)
        await eventually(lambda: len(stack.clients) == 2 and stack.client.texts == ["open Safari"])
        # The stopped task may still be running inside the old Claude Code.
        # Whatever it asks for now is refused, and its late result counts for nothing.
        late = await old.runner.call("key", {"keys": "cmd+delete", "observe": False})
        await old_client.queue.put(result(**STOPPED_TURN))
        await asyncio.sleep(0.05)
        return old, old_client, late

    old, old_client, late = run(go())
    assert late["is_error"] and not [call for call in stack.ctl.calls if call[0] != "release_all"]
    assert old_client.texts == ["delete the folder"]
    assert stack.session is not old and not stack.session.gate.killed
    assert stack.manager.state == "thinking" and stack.listener.done == []
    assert stack.listener.errors == [STOP_IGNORED], "said once, and nothing else went wrong"
    assert any("not acknowledged" in line for line in stack.log)


def test_an_instruction_given_while_an_ignored_stop_runs_out_goes_to_a_new_session_alone(monkeypatch):
    monkeypatch.setattr(sdk_brain, "INTERRUPT_WAIT_S", 0.05)
    stack = Stack()

    async def go():
        await stack.running_task("first")
        stop = stack.press_stop()
        await asyncio.sleep(0.01)
        assert await asyncio.wait_for(stack.manager.submit("second"), 2) is True  # given during the wait
        await stop
        await eventually(lambda: len(stack.clients) == 2 and stack.client.texts == ["second"])
        await stack.feed(init(), result())
        await stack.manager.submit("third")
        await eventually(lambda: stack.client.texts == ["second", "third"])

    run(go())
    assert stack.clients[0].texts == ["first"]
    assert stack.clients[1].texts == ["second", "third"]
    assert stack.manager.state == "thinking"
