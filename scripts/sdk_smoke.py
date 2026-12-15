"""Smoke test. Sends one small request through Claude Code.

    .venv/bin/python scripts/sdk_smoke.py

It checks what only a real session can show: which sign-in the session runs
on, that Claude sees Spelunking's tools and nothing else, and that a tool call
with an image result comes back. The screen and mouse are stand-ins, so
nothing on the Mac is touched. It uses a little Claude usage.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

from claude_agent_sdk import ClaudeSDKClient
from claude_agent_sdk.types import AssistantMessage, ResultMessage, SystemMessage, TextBlock, ToolUseBlock

from spelunking.claude_cli import auth_status, find_claude
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.gate import Gate
from spelunking.geometry import ScreenGeometry
from spelunking.policy import OpenPolicy, SignInRefused
from spelunking.prompts import build_system_prompt
from spelunking.screen import FakeScreen
from spelunking.sdk_brain import NO_CLAUDE_CODE, TOOL_PREFIX, build_options
from spelunking.tools import NullOverlay, ToolRunner


class _NoConfirm:
    async def ask(self, summary: str):
        return (False, "This is a smoke test.")


async def main() -> int:
    config = Config()
    cli = find_claude(config.claude_path)
    if cli is None:
        print(NO_CLAUDE_CODE)
        return 1
    auth = auth_status(cli) or {}
    policy = OpenPolicy(auth_check=lambda path: auth)
    policy.before_start(os.environ, cli, print)
    print(f"claude: {cli}")
    for line in policy.check(os.environ, cli):
        print(f"sign-in: {line.detail}")

    geometry = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    screen = FakeScreen(geometry)
    runner = ToolRunner(FakeController(), screen, Gate(), NullOverlay(), _NoConfirm(), config,
                        opener=lambda kind, value: None)
    failures = []
    tools_called = []
    reply = []
    with tempfile.TemporaryDirectory() as cwd:
        options = build_options(config, runner, build_system_prompt(geometry), Path(cwd), cli_path=cli)
        client = ClaudeSDKClient(options=options)
        await client.connect()
        try:
            await client.query("Take one screenshot, then reply with exactly: SPELUNKING OK")
            async for message in client.receive_messages():
                if isinstance(message, SystemMessage) and message.subtype == "init":
                    data = message.data
                    print(f"init: apiKeySource={data.get('apiKeySource')} "
                          f"apiProvider={data.get('apiProvider')} model={data.get('model')}")
                    tools = list(data.get("tools") or [])
                    foreign = [t for t in tools if not t.startswith(TOOL_PREFIX)]
                    print(f"init: {len(tools)} tools, {len(foreign)} that are not Spelunking's {foreign[:8]}")
                    for key in ("mcp_servers", "slash_commands", "skills", "plugins", "agents"):
                        if data.get(key):
                            print(f"init: {key}={data.get(key)}")
                    try:
                        policy.on_init(data)
                    except SignInRefused as err:
                        failures.append(str(err))
                        break
                    print(f"billing: {policy.billing_label()}")
                    if foreign:
                        failures.append(f"the session has tools that are not Spelunking's: {foreign}")
                elif isinstance(message, AssistantMessage):
                    if message.error:
                        failures.append(f"assistant error: {message.error}")
                    for block in message.content:
                        if isinstance(block, ToolUseBlock):
                            tools_called.append(block.name)
                        elif isinstance(block, TextBlock) and block.text.strip():
                            reply.append(block.text.strip())
                elif isinstance(message, ResultMessage):
                    print(f"result: subtype={message.subtype} turns={message.num_turns} "
                          f"ms={message.duration_ms} is_error={message.is_error}")
                    if message.is_error:
                        failures.append(f"the turn ended with an error: {message.subtype} {message.result or ''}")
                    break
        finally:
            await client.disconnect()

    print(f"tools called: {tools_called}")
    print(f"reply: {' '.join(reply)[:200]}")
    if f"{TOOL_PREFIX}screenshot" not in tools_called:
        failures.append("Claude did not call the screenshot tool")
    if screen.captures < 1:
        failures.append("the screenshot tool never ran")
    if "SPELUNKING OK" not in " ".join(reply):
        failures.append("the reply did not contain SPELUNKING OK")
    for failure in failures:
        print(f"FAIL  {failure}")
    if not failures:
        print("ok    the session, tool isolation and an image tool result all work")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
