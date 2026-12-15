import asyncio
import time

import pytest
from claude_agent_sdk import ClaudeAgentOptions
from claude_agent_sdk.types import AssistantMessage, RateLimitEvent, RateLimitInfo, TextBlock, ToolUseBlock

from fakes import FakePolicy, RecordingListener, RecordingOverlay, ScriptedConfirmer
from helpers import run
from sdk_fakes import FakeClient, hold_captures, init, result, until
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.gate import Gate
from spelunking.geometry import ScreenGeometry
from spelunking.policy import OpenPolicy, SignInRefused
from spelunking.screen import FakeScreen
from spelunking.sdk_brain import (
    NO_CLAUDE_CODE, SESSION_ENV, STOP_IGNORED, AgentSdkBrain, SessionError, build_options, make_sdk_tools,
)
from spelunking.tools import TOOL_SPECS, ToolRunner
from spelunking.usage import TaskUsage

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)


async def instant(_s):
    await asyncio.sleep(0)


def make_runner():
    return ToolRunner(FakeController(), FakeScreen(GEO), Gate(), RecordingOverlay(),
                      ScriptedConfirmer(), Config(), opener=lambda k, v: None, sleep=instant)


class Rig:
    def __init__(self, policy=None, environ=None):
        self.listener = RecordingListener()
        self.client = FakeClient()
        self.policy = policy or FakePolicy()
        self.environ = {"PATH": "/usr/bin"} if environ is None else environ
        self.log = []
        self.brain = AgentSdkBrain(
            Config(), make_runner(), self.listener, "PROMPT", policy=self.policy,
            client_factory=self._factory, environ=self.environ, log=self.log.append,
        )

    def _factory(self, options):
        self.client.options = options
        return self.client

    async def feed(self, *messages):
        """Hand messages to the pump and wait until it has dealt with them. An
        instruction that goes out from inside the pump takes a worker thread."""
        before = self.client.handled
        for m in messages:
            await self.client.queue.put(m)
        deadline = time.monotonic() + 2.0
        while self.client.handled - before < len(messages) and time.monotonic() < deadline:
            pump = self.brain._pump
            if pump is None or pump.done():
                break
            await asyncio.sleep(0.005)
        for _ in range(8):
            await asyncio.sleep(0)


def test_build_options_isolates_the_session(tmp_path):
    opts = build_options(Config(), make_runner(), "PROMPT", tmp_path, cli_path="/x/claude")
    assert isinstance(opts, ClaudeAgentOptions)
    assert opts.tools == [] and opts.setting_sources == [] and opts.skills == []
    assert opts.strict_mcp_config is True and opts.permission_mode == "dontAsk"
    assert opts.allowed_tools == ["mcp__spelunking__*"]
    assert opts.system_prompt == "PROMPT" and opts.model == "claude-haiku-5-5"
    assert opts.thinking == {"type": "disabled"}
    assert opts.cwd == str(tmp_path) and opts.cli_path == "/x/claude"
    for key, value in SESSION_ENV.items():
        assert opts.env[key] == value
    assert SESSION_ENV["ENABLE_TOOL_SEARCH"] == "false"
    assert SESSION_ENV["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1"
    assert SESSION_ENV["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert SESSION_ENV["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert opts.mcp_servers["spelunking"]["type"] == "sdk"


def test_smart_tier_uses_adaptive_thinking_and_the_smart_model(tmp_path):
    opts = build_options(Config(model_tier="smart"), make_runner(), "P", tmp_path, cli_path="/x/claude")
    assert opts.model == "claude-sonnet-5-5" and opts.thinking == {"type": "adaptive"}


def test_session_options_always_name_the_claude_code_to_start(tmp_path):
    # Handed no path, the Agent SDK starts the copy of Claude Code it carries.
    with pytest.raises(TypeError):
        build_options(Config(), make_runner(), "P", tmp_path)
    with pytest.raises(SessionError, match="was not found"):
        build_options(Config(), make_runner(), "P", tmp_path, cli_path=None)


def test_no_session_starts_when_no_claude_code_is_installed(monkeypatch):
    # Spelunking only ever starts the Claude Code its user installed. When there
    # is none it says so. It never falls back to the copy inside the Agent SDK.
    monkeypatch.setattr("spelunking.claude_cli.find_claude", lambda configured: None)
    rig = Rig()
    with pytest.raises(SessionError, match="was not found"):
        run(rig.brain.start())
    assert rig.client.options is None and not rig.client.connected, "nothing was started"
    assert rig.policy.calls == [], "there is no sign-in to ask about"
    assert rig.listener.errors == [NO_CLAUDE_CODE] and rig.listener.states[-1] == "error"
    assert rig.brain.failure == NO_CLAUDE_CODE


def test_sdk_tools_cover_every_spec_and_call_the_runner():
    runner = make_runner()
    tools = make_sdk_tools(runner)
    assert [t.name for t in tools] == [s.name for s in TOOL_SPECS]
    by_name = {t.name: t for t in tools}
    shot = run(by_name["screenshot"].handler({}))
    assert any(c["type"] == "image" for c in shot["content"]) and shot["is_error"] is False
    bad = run(by_name["click"].handler({"x": 9999, "y": 1}))
    assert bad["is_error"] is True
    assert by_name["click"].input_schema == next(s.schema for s in TOOL_SPECS if s.name == "click")


def test_text_and_tool_use_are_forwarded():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.feed(init(), AssistantMessage(
            content=[TextBlock("Opening Safari."),
                     ToolUseBlock(id="t1", name="mcp__spelunking__open_app", input={"name": "Safari"})],
            model="claude-haiku-5-5"))

    run(go())
    assert rig.client.texts == ["open Safari"]
    assert rig.listener.texts == ["Opening Safari."]
    assert rig.listener.tools == [("open_app", {"name": "Safari"})]
    assert rig.listener.states[-1] == "acting" and rig.brain.busy


def test_result_marks_idle_and_reports_done():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.feed(init(), result())

    run(go())
    assert not rig.brain.busy
    assert rig.listener.done == [(True, None)] and rig.listener.states[-1] == "idle"


def test_error_result_reports_done_false_with_reason():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(init(), result(subtype="error_max_turns", is_error=True))

    run(go())
    ok, summary = rig.listener.done[-1]
    assert ok is False and "error_max_turns" in summary


def test_send_while_busy_interrupts_then_sends_after_result():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.feed(init())
        await rig.brain.send("no, Chrome")
        assert rig.client.interrupts == 1 and rig.client.texts == ["open Safari"]
        await rig.feed(result(subtype="error_during_execution", is_error=True,
                              terminal_reason="aborted_tools"))

    run(go())
    assert rig.client.texts == ["open Safari", "no, Chrome"]
    assert rig.brain.busy and rig.listener.errors == [] and rig.listener.done == []
    assert rig.listener.states[-1] == "thinking"


def test_two_steers_while_busy_are_merged_into_one_message():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.brain.send("no, Chrome")
        await rig.brain.send("and go to example.com")
        await rig.feed(result(subtype="error_during_execution", is_error=True))

    run(go())
    assert rig.client.interrupts == 1
    assert rig.client.texts == ["open Safari", "no, Chrome\nand go to example.com"]


def test_interrupted_result_is_not_reported_as_error():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        task = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0)
        await rig.feed(result(subtype="error_during_execution", is_error=True,
                              terminal_reason="aborted_streaming"))
        await asyncio.wait_for(task, 1)

    run(go())
    assert rig.client.interrupts == 1 and not rig.brain.busy
    assert rig.listener.errors == [] and rig.listener.done == []


def test_interrupt_drops_a_pending_steer():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.brain.send("no, Chrome")
        task = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0)
        await rig.feed(result(subtype="error_during_execution", is_error=True))
        await asyncio.wait_for(task, 1)

    run(go())
    assert rig.client.texts == ["open Safari"] and not rig.brain.busy


def test_interrupt_when_idle_does_nothing():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await asyncio.wait_for(rig.brain.interrupt(), 1)

    run(go())
    assert rig.client.interrupts == 0


def test_a_stop_claude_code_does_not_answer_ends_the_session(monkeypatch):
    monkeypatch.setattr("spelunking.sdk_brain.INTERRUPT_WAIT_S", 0.05)
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.brain.send("no, Chrome")
        await rig.feed(init(), result(subtype="error_during_execution", is_error=True, cost=0.01, tokens=5))
        assert rig.client.texts == ["open Safari", "no, Chrome"]
        await asyncio.wait_for(rig.brain.interrupt(), 2)  # the second turn never answers
        with pytest.raises(SessionError):
            await rig.brain.send("and now this")
        await asyncio.sleep(0.05)  # anything the closed connection stirs up has happened by now

    run(go())
    assert rig.brain.failure == STOP_IGNORED and not rig.brain.busy
    assert rig.brain.runner.gate.killed and rig.client.disconnected
    assert rig.client.texts == ["open Safari", "no, Chrome"]
    # What the task had used is still reported, and the user is told once.
    assert rig.listener.usage == [TaskUsage(0.01, 5, "test label")]
    assert rig.listener.errors == [STOP_IGNORED] and rig.listener.states[-1] == "error"
    assert any("not acknowledged" in line for line in rig.log)


def test_a_stop_gives_up_in_time_when_the_interrupt_call_itself_never_returns(monkeypatch):
    monkeypatch.setattr("spelunking.sdk_brain.INTERRUPT_WAIT_S", 0.05)
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")

        async def hang():
            rig.client.interrupts += 1
            await asyncio.Event().wait()

        rig.client.interrupt = hang
        began = time.monotonic()
        try:
            await asyncio.wait_for(rig.brain.interrupt(), 2)
        except asyncio.TimeoutError:
            pytest.fail("the stop never came back")
        return time.monotonic() - began

    took = run(go())
    assert took < 1.0 and rig.client.interrupts == 1
    assert rig.brain.failure == STOP_IGNORED and rig.client.disconnected


def test_closing_the_session_ends_a_stop_that_is_still_waiting():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        waiting = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        await rig.brain.stop()
        try:
            await asyncio.wait_for(waiting, 1)
        except asyncio.TimeoutError:
            pytest.fail("the stop went on waiting for a session that was closed")

    run(go())
    assert rig.listener.errors == [] and rig.brain.failure is None


def test_closing_the_session_while_the_interrupt_call_hangs_reports_nothing(monkeypatch):
    monkeypatch.setattr("spelunking.sdk_brain.INTERRUPT_WAIT_S", 0.05)
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")

        async def hang():
            await asyncio.Event().wait()

        rig.client.interrupt = hang
        waiting = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        await rig.brain.stop()
        await asyncio.wait_for(waiting, 1)

    run(go())
    assert rig.listener.errors == [] and rig.brain.failure is None


def test_rate_limit_event_reaches_listener():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.feed(RateLimitEvent(
            rate_limit_info=RateLimitInfo(status="allowed_warning", rate_limit_type="five_hour",
                                          utilization=0.82), uuid="u", session_id="s"))

    run(go())
    assert rig.listener.limits == [("five_hour", 0.82, "allowed_warning")]


def test_assistant_error_reaches_listener():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(init(), AssistantMessage(content=[], model="m", error="rate_limit"))

    run(go())
    assert rig.listener.errors and "limit" in rig.listener.errors[-1].lower()


def test_lost_connection_reports_error_state():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(RuntimeError("pipe closed"))

    run(go())
    assert rig.listener.states[-1] == "error" and not rig.brain.busy
    assert "pipe closed" in rig.listener.errors[-1]


def test_stop_disconnects_quietly():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.stop()

    run(go())
    assert rig.client.disconnected and rig.listener.errors == []


def limit(status="allowed", kind="five_hour", utilization=0.5, **raw):
    return RateLimitEvent(
        rate_limit_info=RateLimitInfo(status=status, rate_limit_type=kind, utilization=utilization, raw=raw),
        uuid="u", session_id="s")


def test_failure_is_exposed_so_a_broken_session_can_be_replaced():
    rig = Rig()

    async def go():
        await rig.brain.start()
        assert rig.brain.failure is None
        await rig.feed(RuntimeError("pipe closed"))

    run(go())
    assert "pipe closed" in rig.brain.failure


def _refused(rig):
    result = run(rig.brain.runner.call("screenshot", {}))
    return result["is_error"] and "Stopped" in result["content"][0]["text"]


def test_a_lost_connection_refuses_further_actions_and_disconnects():
    # Claude Code can still be in the middle of a turn, calling tools, after
    # Spelunking has stopped listening to it. Nothing may run from then on.
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(RuntimeError("pipe closed"))

    run(go())
    assert rig.brain.runner.gate.killed and _refused(rig)
    assert rig.client.interrupts == 1 and rig.client.disconnected


def test_a_listener_that_fails_mid_turn_ends_the_session_the_same_way():
    rig = Rig()

    def broken(text):
        raise ValueError("caption failed")

    rig.listener.on_text = broken

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(init(), AssistantMessage(content=[TextBlock(text="Opening Safari.")], model="m"))

    run(go())
    assert rig.brain.runner.gate.killed and rig.client.disconnected
    assert rig.brain.failure and rig.listener.states[-1] == "error"


def test_claude_code_exiting_on_its_own_refuses_further_actions():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        await rig.feed(None)

    run(go())
    assert rig.brain.runner.gate.killed and rig.client.disconnected
    assert "exited" in rig.listener.errors[-1]


def test_claude_codes_own_output_reaches_the_log_only_when_the_session_fails():
    rig = Rig()
    logged = []
    rig.brain._log = logged.append

    async def go():
        await rig.brain.start()
        await rig.brain.send("x")
        rig.brain._on_stderr("warning: " + "y" * 1000)
        rig.brain._on_stderr("the last thing Claude Code said")
        assert logged == []  # nothing is written while the session is healthy
        await rig.feed(RuntimeError("pipe closed"))

    run(go())
    kept = [line for line in logged if line.startswith("claude: ")]
    assert len(kept) == 2 and "the last thing Claude Code said" in kept[1]
    assert all(len(line) <= 320 for line in kept)


def test_start_asks_the_policy_then_connects_and_reports_idle():
    rig = Rig()
    run(rig.brain.start())
    assert rig.policy.calls[0][0] == "before_start" and rig.policy.calls[0][1] == rig.environ
    assert rig.client.connected and rig.listener.states[-1] == "idle"


def test_a_policy_that_refuses_the_start_is_reported_and_nothing_connects():
    policy = FakePolicy()
    policy.refuse_start = "Not allowed."
    rig = Rig(policy)
    with pytest.raises(SignInRefused):
        run(rig.brain.start())
    assert rig.listener.errors == ["Not allowed."] and rig.listener.states[-1] == "error"
    assert not rig.client.connected and rig.brain.failure == "Not allowed."


def test_a_policy_that_refuses_the_first_message_ends_the_session():
    policy = FakePolicy()
    policy.refuse_init = "Wrong sign-in."
    rig = Rig(policy)

    async def go():
        await rig.brain.start()
        await rig.feed(init(source="user"))
        with pytest.raises(SessionError):
            await rig.brain.send("again")

    run(go())
    assert rig.listener.errors == ["Wrong sign-in."] and rig.brain.runner.gate.killed
    assert rig.client.disconnected and rig.brain.failure == "Wrong sign-in."
    assert rig.policy.calls[-1] == ("on_init", init(source="user").data)


def test_a_policy_can_end_the_session_on_a_rate_limit_event():
    for stop in ("Stopped.", None):
        policy = FakePolicy()
        policy.stop_on_limit = stop
        rig = Rig(policy)

        async def go():
            await rig.brain.start()
            await rig.feed(init(), RateLimitEvent(
                rate_limit_info=RateLimitInfo(status="allowed", rate_limit_type="overage"),
                uuid="u", session_id="s"))

        run(go())
        assert (rig.brain.failure == "Stopped.") is (stop is not None)
        assert rig.client.disconnected is (stop is not None)
        # When the policy ends the session its own words explain why. The
        # general notice about the limit is shown only when the session goes on.
        assert rig.listener.limits == ([] if stop else [("overage", None, "allowed")])


def test_the_policy_hears_of_a_limit_before_anything_is_shown():
    # What the policy does with a notice (the wrapper's ten minute block, say)
    # must not depend on the interface getting through its own part.
    rig = Rig()

    def broken(kind, utilization, status):
        raise RuntimeError("the interface fell over")

    rig.listener.on_limit = broken

    async def go():
        await rig.brain.start()
        await rig.feed(init(), RateLimitEvent(
            rate_limit_info=RateLimitInfo(status="allowed", rate_limit_type="overage"),
            uuid="u", session_id="s"))

    run(go())
    assert rig.policy.calls[-1][0] == "on_rate_limit"


def test_with_the_open_policy_nothing_in_the_environment_is_touched(monkeypatch):
    monkeypatch.setattr("spelunking.policy.auth_status", lambda cli: None)
    environ = {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "sk-x"}
    listener, client = RecordingListener(), FakeClient()
    brain = AgentSdkBrain(Config(), make_runner(), listener, "PROMPT", OpenPolicy(),
                          client_factory=lambda options: client, environ=environ)
    run(brain.start())
    assert environ == {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "sk-x"} and client.connected


def test_a_session_cannot_be_built_without_a_sign_in_policy(monkeypatch):
    monkeypatch.setattr("spelunking.policy.auth_status", lambda cli: None)  # never the real Claude Code
    with pytest.raises(TypeError):
        AgentSdkBrain(Config(), make_runner(), RecordingListener(), "PROMPT")
    with pytest.raises(TypeError, match="sign-in policy"):
        AgentSdkBrain(Config(), make_runner(), RecordingListener(), "PROMPT", None)


# -- the screenshot that goes out with an instruction ---------------------------


def test_an_instruction_goes_out_with_a_screenshot():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")

    run(go())
    (message,) = rig.client.queries[0]
    text, image = message["message"]["content"]
    assert message["type"] == "user" and text == {"type": "text", "text": "open Safari"}
    assert message["message"]["role"] == "user" and message["parent_tool_use_id"] is None
    assert image["type"] == "image" and image["source"]["media_type"] == "image/jpeg"
    assert not rig.brain.runner.gate.stale


def test_no_screenshot_goes_out_while_the_user_has_control_or_the_capture_fails():
    for spoil in ("hold", "broken"):
        rig = Rig()
        if spoil == "hold":
            rig.brain.runner.gate.hold("bar")
        else:
            rig.brain.runner.screen.capture = lambda: 1 / 0

        async def go():
            await rig.brain.start()
            await rig.brain.send("open Safari")

        run(go())
        assert rig.client.queries == ["open Safari"] and rig.brain.runner.gate.stale


def test_a_steer_gets_a_view_taken_when_it_goes_out_not_when_it_was_typed():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.brain.send("two")
        assert rig.brain.runner.screen.captures == 1
        await rig.feed(result(subtype="error_during_execution", is_error=True))

    run(go())
    assert rig.client.texts == ["one", "two"] and rig.brain.runner.screen.captures == 2


def test_a_stop_during_the_capture_keeps_the_instruction_from_going_out():
    rig = Rig()
    gate, screen = rig.brain.runner.gate, rig.brain.runner.screen
    real = screen.capture
    screen.capture = lambda: (gate.kill(), real())[1]

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")

    run(go())
    assert rig.client.queries == [] and rig.brain.busy is False


def test_a_stop_during_the_capture_returns_at_once_and_sends_claude_nothing():
    rig = Rig()
    started, release = hold_captures(rig.brain.runner.screen)

    async def go():
        await rig.brain.start()
        first = asyncio.create_task(rig.brain.send("open Safari"))
        await until(started)
        rig.brain.runner.gate.kill()  # what stopping a session does first
        stop = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        release.set()
        began = time.monotonic()
        await asyncio.wait_for(stop, 2)
        await first
        return time.monotonic() - began

    waited = run(go())
    assert rig.client.queries == [] and rig.client.interrupts == 0
    assert rig.brain.busy is False and waited < 1


def test_after_a_stop_during_the_capture_only_what_was_asked_next_goes_out():
    rig = Rig()
    gate = rig.brain.runner.gate
    started, release = hold_captures(rig.brain.runner.screen)

    async def go():
        await rig.brain.start()
        first = asyncio.create_task(rig.brain.send("delete the folder"))
        await until(started)
        gate.kill()
        stop = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        gate.reset()  # what a session does for the next instruction
        await rig.brain.send("open Safari")
        release.set()
        await asyncio.wait_for(stop, 2)
        await first

    run(go())
    assert rig.client.texts == ["open Safari"] and rig.client.interrupts == 0
    assert rig.brain.busy


def test_a_stop_during_the_capture_of_a_later_instruction_interrupts_nothing_either():
    # The turn before has ended, so nothing is in flight while the picture for
    # the next instruction is taken. A stop then has nothing to interrupt.
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(init(), result())
        started, release = hold_captures(rig.brain.runner.screen)
        sending = asyncio.create_task(rig.brain.send("two"))
        await until(started)
        stopping = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        release.set()
        await asyncio.wait_for(asyncio.gather(sending, stopping), 2)

    run(go())
    assert rig.client.interrupts == 0 and rig.client.texts == ["one"] and not rig.brain.busy


def test_a_steer_during_the_capture_goes_out_with_the_instruction_in_one_message():
    rig = Rig()
    started, release = hold_captures(rig.brain.runner.screen)

    async def go():
        await rig.brain.start()
        first = asyncio.create_task(rig.brain.send("open Safari"))
        await until(started)
        await rig.brain.send("and go to example.com")
        release.set()
        await first

    run(go())
    assert rig.client.texts == ["open Safari\nand go to example.com"]
    # Nothing had been sent, so there was no turn for Claude Code to interrupt.
    assert rig.client.interrupts == 0 and rig.brain.busy
    (message,) = rig.client.queries[0]
    assert [block["type"] for block in message["message"]["content"]] == ["text", "image"]


def test_a_capture_that_takes_too_long_does_not_hold_the_instruction_back(monkeypatch):
    monkeypatch.setattr("spelunking.sdk_brain.VIEW_WAIT_S", 0.05)
    rig = Rig()
    started, release = hold_captures(rig.brain.runner.screen)

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        sent = list(rig.client.queries)
        release.set()
        return sent

    assert run(go()) == ["open Safari"]
    assert rig.brain.runner.gate.stale and rig.brain.busy
    assert any("view for the instruction" in line and "TimeoutError" in line for line in rig.log)


# -- what a task used -----------------------------------------------------------


def test_each_task_reports_its_own_cost_from_the_running_total():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result(cost=0.002, tokens=5000))
        await rig.brain.send("two")
        await rig.feed(result(cost=0.005, tokens=7000))

    run(go())
    first, second = rig.listener.usage
    assert first == TaskUsage(0.002, 5000, "test label")
    assert second.cost_usd == pytest.approx(0.003) and second.tokens == 7000
    assert rig.listener.done == [(True, None), (True, None)]


def test_usage_is_reported_before_the_task_is_reported_done():
    rig = Rig()
    order = []
    rig.listener.on_usage = lambda usage: order.append("usage")
    rig.listener.on_done = lambda ok, summary: order.append("done")

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result(cost=0.002, tokens=5000))

    run(go())
    assert order == ["usage", "done"]


def test_tokens_count_input_cache_and_output():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result(cost=0.01, usage={
            "input_tokens": 2, "cache_creation_input_tokens": 300, "cache_read_input_tokens": 4000,
            "output_tokens": 50, "server_tool_use": {"web_search_requests": 0}, "service_tier": "standard",
        }))
        await rig.brain.send("two")
        await rig.feed(result(cost=0.02, usage={"input_tokens": None, "output_tokens": "many"}))

    run(go())
    assert [u.tokens for u in rig.listener.usage] == [4352, 0]


def test_a_steered_task_is_reported_once_with_both_parts():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.brain.send("two")
        await rig.feed(result(subtype="error_during_execution", is_error=True, cost=0.001, tokens=1000))
        assert rig.listener.usage == []
        await rig.feed(result(cost=0.004, tokens=3000))

    run(go())
    (usage,) = rig.listener.usage
    assert usage.cost_usd == pytest.approx(0.004) and usage.tokens == 4000


def test_a_stopped_task_still_reports_what_it_used():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        stopping = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0)
        await rig.feed(result(subtype="error_during_execution", is_error=True, cost=0.001, tokens=900))
        await stopping

    run(go())
    assert rig.listener.usage == [TaskUsage(0.001, 900, "test label")] and rig.listener.done == []


def test_a_task_that_ends_because_the_session_failed_still_reports_what_it_used():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("open Safari")
        await rig.brain.send("no, Chrome")
        await rig.feed(init(), result(subtype="error_during_execution", is_error=True, cost=0.02, tokens=7))
        await rig.feed(RuntimeError("pipe closed"))

    run(go())
    assert rig.listener.usage == [TaskUsage(0.02, 7, "test label")]
    assert rig.listener.states[-1] == "error" and "pipe closed" in rig.listener.errors[-1]


def test_a_steer_stopped_before_it_went_out_still_reports_the_first_part():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.brain.send("two")
        started, release = hold_captures(rig.brain.runner.screen)
        feeding = asyncio.create_task(rig.feed(
            result(subtype="error_during_execution", is_error=True, cost=0.001, tokens=1000)))
        await until(started)
        rig.brain.runner.gate.kill()
        stop = asyncio.create_task(rig.brain.interrupt())
        await asyncio.sleep(0.01)
        release.set()
        await asyncio.wait_for(stop, 2)
        await feeding

    run(go())
    assert rig.client.texts == ["one"] and rig.brain.busy is False
    assert rig.listener.usage == [TaskUsage(0.001, 1000, "test label")] and rig.listener.done == []


def test_no_cost_figure_and_a_total_that_starts_again_are_both_handled():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result(tokens=800))
        await rig.brain.send("two")
        await rig.feed(result(cost=0.010, tokens=100))
        await rig.brain.send("three")
        await rig.feed(result(cost=0.004, tokens=100))

    run(go())
    assert [u.cost_usd for u in rig.listener.usage] == [None, pytest.approx(0.010), pytest.approx(0.004)]


def test_a_result_with_no_usage_at_all_reports_zero_and_does_not_fail():
    rig = Rig()

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result())

    run(go())
    assert rig.listener.usage == [TaskUsage(None, 0, "test label")]
    assert rig.listener.done == [(True, None)] and rig.listener.errors == []


def test_a_listener_that_fails_on_usage_does_not_end_the_session():
    rig = Rig()

    def broken(usage):
        raise RuntimeError("the meter broke")

    rig.listener.on_usage = broken

    async def go():
        await rig.brain.start()
        await rig.brain.send("one")
        await rig.feed(result(cost=0.002, tokens=10))

    run(go())
    assert rig.listener.done == [(True, None)] and rig.brain.failure is None
    assert any("usage" in line for line in rig.log)
