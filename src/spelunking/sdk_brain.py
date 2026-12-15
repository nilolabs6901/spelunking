"""The Claude brain: one Agent SDK session driven through Claude Code.

The session is isolated from the user's own Claude Code setup (no settings,
plugins, hooks, skills, connectors or built-in tools). Which sign-in it may
run on is not decided here: a sign-in policy is asked before the session
starts, at each turn's first message and at each usage-limit notice.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import math
import os
from pathlib import Path
from typing import Callable, MutableMapping

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, SdkMcpTool, create_sdk_mcp_server
from claude_agent_sdk.types import (
    AssistantMessage, RateLimitEvent, ResultMessage, SystemMessage, TextBlock, ToolUseBlock,
    UserMessage,
)

from . import __version__, claude_cli
from .brain import BrainListener, SessionError
from .config import Config, home
from .policy import SignInPolicy, SignInRefused, required
from .tools import TOOL_SPECS, ToolRunner
from .usage import TaskUsage

SERVER_NAME = "spelunking"
TOOL_PREFIX = f"mcp__{SERVER_NAME}__"

SESSION_ENV: dict[str, str] = {
    # Load Spelunking's few tools up front instead of making Claude search for them.
    "ENABLE_TOOL_SEARCH": "false",
    # Write no transcript, prompt history or screenshot files.
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    # Keep the user's claude.ai connectors out of the session.
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
}

INTERRUPT_WAIT_S = 5.0
# How long an instruction waits for its picture of the screen before it goes out
# without one. Shorter than INTERRUPT_WAIT_S, so a stop never gives up on it.
VIEW_WAIT_S = 3.0
# The parts of a turn's token usage that add up to what the turn used.
_TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
# Claude Code's own error output: how much is remembered for the log when a session fails.
STDERR_LINES = 20
STDERR_LINE_CHARS = 300
NO_CLAUDE_CODE = ("Claude Code was not found on this Mac. Install it, or set claude_path in the "
                  "config file to where it is.")
# Shown when a stop got no answer from Claude Code within INTERRUPT_WAIT_S.
STOP_IGNORED = ("Claude Code did not stop when asked, so Spelunking closed that session. "
                "Your next instruction starts a new one.")
_ASSISTANT_ERRORS = {
    "authentication_failed": "Claude Code is not signed in. Set ANTHROPIC_API_KEY in the shell you start "
                             "Spelunking from, then try again.",
    "billing_error": "Claude reported a billing problem with the account.",
    "rate_limit": "Claude reported a usage limit. Try again after it resets.",
    "invalid_request": "Claude rejected the request.",
    "server_error": "Claude had a server error. Try again.",
}


async def _user_message(text: str, blocks: list[dict]):
    """One user message holding the instruction and the picture sent with it."""
    yield {
        "type": "user",
        "message": {"role": "user", "content": [{"type": "text", "text": text}, *blocks]},
        "parent_tool_use_id": None,
    }


def make_sdk_tools(runner: ToolRunner) -> list[SdkMcpTool]:
    def bind(name: str):
        async def handler(args: dict) -> dict:
            return await runner.call(name, args)

        return handler

    return [
        SdkMcpTool(name=spec.name, description=spec.description, input_schema=spec.schema,
                   handler=bind(spec.name))
        for spec in TOOL_SPECS
    ]


def build_options(
    config: Config,
    runner: ToolRunner,
    system_prompt: str,
    cwd: Path,
    *,
    cli_path: str | None,
    stderr: Callable[[str], None] | None = None,
) -> ClaudeAgentOptions:
    if not cli_path:
        # Handed no path, the Agent SDK starts the copy of Claude Code it carries.
        # Only the one the user installed and signed in to is ever started.
        raise SessionError(NO_CLAUDE_CODE)
    smart = config.model_tier == "smart"
    env = dict(SESSION_ENV)
    env["CLAUDE_AGENT_SDK_CLIENT_APP"] = f"spelunking/{__version__}"
    return ClaudeAgentOptions(
        tools=[],  # no built-in tools: no shell, no file access, no web
        allowed_tools=[f"{TOOL_PREFIX}*"],
        system_prompt=system_prompt,
        mcp_servers={SERVER_NAME: create_sdk_mcp_server(SERVER_NAME, __version__, make_sdk_tools(runner))},
        strict_mcp_config=True,
        permission_mode="dontAsk",
        model=config.model,
        cwd=str(cwd),
        cli_path=cli_path,
        setting_sources=[],
        skills=[],
        thinking={"type": "adaptive"} if smart else {"type": "disabled"},
        effort="medium" if smart else config.effort,
        env=env,
        stderr=stderr,
    )


class AgentSdkBrain:
    def __init__(
        self,
        config: Config,
        runner: ToolRunner,
        listener: BrainListener,
        system_prompt: str,
        policy: SignInPolicy,
        client_factory: Callable[[ClaudeAgentOptions], object] | None = None,
        environ: MutableMapping[str, str] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.runner = runner
        self.listener = listener
        self.system_prompt = system_prompt
        self._client_factory = client_factory or ClaudeSDKClient
        self._environ = os.environ if environ is None else environ
        self._policy: SignInPolicy = required(policy)
        self._log = log or (lambda line: None)
        self._client = None
        self._pump: asyncio.Task | None = None
        self.busy = False
        self.model: str | None = None
        self._pending: str | None = None
        self._interrupting = False
        self._stop_requested = False
        self._in_flight = False  # an instruction went out and its result has not come back
        self._stops = 0  # how many times a stop was asked for
        # What the task in progress has used so far. A task that is steered
        # takes more than one turn, and is reported once, when it ends.
        self._cost_seen = 0.0  # Claude Code's running total at the last result
        self._task_cost: float | None = None
        self._task_tokens = 0
        self._task_turns = 0
        self._stopping = False
        self._failed: str | None = None
        self._result_event = asyncio.Event()
        self._stderr: collections.deque[str] = collections.deque(maxlen=STDERR_LINES)

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        self.listener.on_state("starting")
        cli = claude_cli.find_claude(self.config.claude_path)
        if cli is None:
            self._cannot_start(SessionError(NO_CLAUDE_CODE))
        try:
            self._policy.before_start(self._environ, cli, self._log)
        except SignInRefused as err:
            self._cannot_start(SignInRefused(str(err)))
        cwd = home() / "work"
        cwd.mkdir(parents=True, exist_ok=True)
        options = build_options(self.config, self.runner, self.system_prompt, cwd,
                                stderr=self._on_stderr, cli_path=cli)
        self._client = self._client_factory(options)
        try:
            await self._client.connect()
        except Exception as exc:
            self._client = None
            self._log_stderr()
            message = f"Could not start Claude Code: {exc}"
            self.listener.on_error(message)
            self.listener.on_state("error")
            raise
        self._pump = asyncio.create_task(self._pump_loop())
        self.listener.on_state("idle")

    def _cannot_start(self, error: Exception) -> None:
        """Say why no session starts, then raise `error`. Nothing was started."""
        self._failed = str(error)
        self.listener.on_error(self._failed)
        self.listener.on_state("error")
        raise error

    def _on_stderr(self, line: str) -> None:
        # Kept in memory only. It is written to the log if the session fails,
        # so a working session leaves nothing of Claude Code's output on disk.
        self._stderr.append(line.rstrip()[:STDERR_LINE_CHARS])

    def _log_stderr(self) -> None:
        while self._stderr:
            self._log(f"claude: {self._stderr.popleft()}")

    async def stop(self) -> None:
        self._stopping = True
        self.busy = False
        self._pending = None
        self._result_event.set()  # a stop that was waiting for Claude has nothing left to wait for
        pump, self._pump = self._pump, None
        if pump is not None and not pump.done():
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pump
        await self._disconnect()

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            with contextlib.suppress(Exception):
                await client.disconnect()

    # -- talking to Claude -------------------------------------------------

    async def send(self, text: str) -> None:
        """Send an instruction. While Claude is busy this steers: the current
        response is interrupted and the new text goes next."""
        if self._failed:
            raise SessionError(self._failed)
        if self._client is None:
            raise RuntimeError("The Claude session is not running.")
        if self.busy:
            self._pending = text if self._pending is None else f"{self._pending}\n{text}"
            self._stop_requested = False
            # While the screen is still being captured nothing has gone out, so
            # there is no turn to interrupt: `_begin` picks the new text up.
            if self._in_flight and not self._interrupting:
                self._interrupting = True
                await self._client.interrupt()
            return
        await self._begin(text)

    async def _begin(self, text: str) -> None:
        """Send an instruction, with a picture of the screen taken at this moment."""
        self.busy = True
        self._result_event.clear()
        self.listener.on_state("thinking")
        while True:
            stops = self._stops
            blocks = await self._view()
            pending, self._pending = self._pending, None
            if self._stops != stops or self.runner.gate.killed:
                # A stop landed while the screen was being captured. It wins:
                # this instruction never goes out.
                self._stop_requested = False
                self._interrupting = False
                self._result_event.set()
                self._report_usage()  # what the turns before a steer used
                if pending is None or self.runner.gate.killed:
                    self.busy = False
                    return
                # Something else was asked after the stop. Only that goes on.
                self._result_event.clear()
                text = pending
                continue
            if pending is None:
                break
            # A steer arrived during the capture. Both go out as one message,
            # with a view taken now.
            text = f"{text}\n{pending}"
        self._in_flight = True
        await self._client.query(_user_message(text, blocks) if blocks else text)

    async def _view(self) -> list[dict]:
        try:
            return await asyncio.wait_for(self.runner.instruction_view(), VIEW_WAIT_S)
        except asyncio.TimeoutError:
            self._log("view for the instruction failed: TimeoutError")
            return []

    async def interrupt(self) -> None:
        """Stop the current response and wait until Claude has let go.

        Claude Code gets INTERRUPT_WAIT_S for all of it: to take the request
        and to end the turn. If that runs out the session is ended, because the
        stopped task may still be running inside Claude Code: see `_give_up`.
        """
        self._stops += 1
        self._pending = None
        if not self.busy or self._client is None:
            return
        self._stop_requested = True
        self._result_event.clear()
        try:
            await asyncio.wait_for(self._let_go(), INTERRUPT_WAIT_S)
        except asyncio.TimeoutError:
            if self._stopping:
                return  # the session was closed meanwhile: there is nothing left to end
            self._log("interrupt was not acknowledged in time")
            await self._give_up()

    async def _let_go(self) -> None:
        if self._in_flight and not self._interrupting:
            self._interrupting = True
            with contextlib.suppress(Exception):
                await self._client.interrupt()
        await self._result_event.wait()

    async def _give_up(self) -> None:
        """End the session because Claude Code did not stop when asked.

        The stopped task may still be running inside Claude Code. So the gate
        stays shut and nothing it asks for is carried out, no further message
        from it is handled, and the connection is closed. This session is never
        used again: the next instruction gets a new one.
        """
        self.runner.gate.kill()
        self._log_stderr()
        try:
            self._fail_state(STOP_IGNORED)
        except Exception as exc:
            self._log(f"reporting a failure failed: {type(exc).__name__}: {exc}")
        await self.stop()

    # -- message pump ------------------------------------------------------

    async def _pump_loop(self) -> None:
        failure: str | None = None
        try:
            async for message in self._client.receive_messages():
                failure = await self._on_message(message)
                if failure:
                    break
            else:
                failure = "Claude Code exited unexpectedly."
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = f"Lost the connection to Claude: {exc}"
        if failure and not self._stopping:
            await self._abort(failure)

    async def _abort(self, failure: str) -> None:
        """End the session after something went wrong.

        Spelunking has stopped listening, but Claude Code may still be in the
        middle of a turn and calling tools. Those are refused before anything
        else happens, then the session is shut down.
        """
        self.runner.gate.kill()
        self._log_stderr()
        try:
            self._fail_state(failure)
        except Exception as exc:
            self._log(f"reporting a failure failed: {type(exc).__name__}: {exc}")
        client = self._client
        if client is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(client.interrupt(), INTERRUPT_WAIT_S)
        await self._disconnect()

    @property
    def failure(self) -> str | None:
        """Why this session can no longer be used, or None while it can."""
        return self._failed

    def _fail_state(self, message: str) -> None:
        self._failed = message
        self.busy = False
        self._in_flight = False
        self._pending = None
        self._interrupting = False
        self._result_event.set()
        self._report_usage()
        self.listener.on_error(message)
        self.listener.on_state("error")

    async def _on_message(self, message) -> str | None:
        """Handle one SDK message. Returns a failure text to abort the session."""
        if isinstance(message, ResultMessage):
            await self._on_result(message)
        elif isinstance(message, AssistantMessage):
            if message.parent_tool_use_id:
                return None
            if message.error:
                self.listener.on_error(_ASSISTANT_ERRORS.get(message.error, "Claude returned an error."))
            for block in message.content:
                if isinstance(block, TextBlock):
                    text = block.text.strip()
                    if text:
                        self.listener.on_text(text)
                elif isinstance(block, ToolUseBlock):
                    self.listener.on_tool(block.name.removeprefix(TOOL_PREFIX), dict(block.input or {}))
                    self.listener.on_state("acting")
        elif isinstance(message, UserMessage):
            if self.busy and not self._interrupting:
                self.listener.on_state("thinking")
        elif isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            # The policy first: what it does with the notice must not depend on
            # the interface. When it ends the session, its own words say why.
            failure = self._policy.on_rate_limit(info)
            if failure is None:
                self.listener.on_limit(info.rate_limit_type, info.utilization, info.status)
            return failure
        elif isinstance(message, SystemMessage) and message.subtype == "init":
            try:
                self._policy.on_init(message.data)
            except SignInRefused as err:
                return str(err)
            self.model = message.data.get("model")
        return None

    async def _on_result(self, message: ResultMessage) -> None:
        self.busy = False
        self._in_flight = False
        self._count(message)
        interrupted = self._interrupting
        stop_requested = self._stop_requested
        self._interrupting = False
        self._stop_requested = False
        pending, self._pending = self._pending, None
        self._result_event.set()
        if pending is not None and not stop_requested:
            # A steer: the task goes on, and so does the count of what it uses.
            await self._begin(pending)
            return
        self._report_usage()
        if interrupted or stop_requested:
            return
        ok = not message.is_error and message.subtype == "success"
        self.listener.on_done(ok, None if ok else self._describe(message))
        self.listener.on_state("idle")

    def _count(self, message: ResultMessage) -> None:
        """Add what a turn used to the task in progress."""
        self._task_turns += 1
        total = message.total_cost_usd
        if isinstance(total, (int, float)) and not isinstance(total, bool) and math.isfinite(total) and total >= 0:
            # Claude Code reports a running total. One that went down means its
            # count began again, so the whole of it belongs to this turn.
            step = total - self._cost_seen if total >= self._cost_seen else total
            self._cost_seen = float(total)
            self._task_cost = (self._task_cost or 0.0) + step
        usage = message.usage if isinstance(message.usage, dict) else {}
        for key in _TOKEN_KEYS:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                self._task_tokens += value

    def _report_usage(self) -> None:
        """Tell the listener, once, what the task that just ended used. A task
        that never got a result from Claude Code has nothing to report."""
        if not self._task_turns:
            return
        cost, tokens = self._task_cost, self._task_tokens
        self._task_cost, self._task_tokens, self._task_turns = None, 0, 0
        try:
            self.listener.on_usage(TaskUsage(cost, tokens, self._policy.billing_label()))
        except Exception as exc:  # the meter must never take a session down
            self._log(f"reporting usage failed: {type(exc).__name__}")

    @staticmethod
    def _describe(message: ResultMessage) -> str:
        parts = [message.subtype]
        if message.api_error_status:
            parts.append(f"HTTP {message.api_error_status}")
        if message.errors:
            parts.append("; ".join(str(e) for e in message.errors)[:200])
        return "Claude stopped: " + ", ".join(parts)
