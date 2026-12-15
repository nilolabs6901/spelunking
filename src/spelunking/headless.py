"""`spelunking --once TEXT`: run one instruction without the bar or overlay.

Captions and actions are printed. Confirmations are asked at the terminal.
Moving the mouse still pauses it and Esc twice still stops it.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Awaitable, Callable

from .arbiter import InputArbiter
from .config import Config
from .control import Controller
from .keys import parse_combo
from .log import open_log
from .manager import BrainMaker, SessionManager
from .messages import limit_message, permissions_message
from .policy import SignInPolicy, required
from .screen import Screen
from .usage import TaskUsage, UsageMeter


def describe(name: str, args: dict) -> str:
    """One line for an action. Typed text is never shown."""
    if name == "type_text":
        text = args.get("text")
        return f"type_text ({len(text) if isinstance(text, str) else 0} characters)"
    try:
        return f"{name} {json.dumps(args, sort_keys=True)}" if args else name
    except (TypeError, ValueError):
        return name


class _Printer:
    """SessionListener and OverlaySink that write to the terminal."""

    def __init__(self, out: Callable[[str], None], ask: Callable[[str], str]) -> None:
        self._out = out
        self._ask = ask
        self.manager: SessionManager | None = None
        self.finished = asyncio.Event()
        self.ok = False
        self.meter = UsageMeter()

    # SessionListener
    def on_state(self, state: str) -> None:
        if state in ("error", "stopped"):
            self.finished.set()

    def on_text(self, text: str) -> None:
        self._out(text)

    def on_tool(self, name: str, args: dict) -> None:
        self._out(f"  {describe(name, args)}")

    def on_done(self, ok: bool, summary: str | None) -> None:
        self.ok = bool(ok)
        if summary:
            self._out(summary)
        self.finished.set()

    def on_error(self, message: str) -> None:
        self._out(f"Error: {message}")

    def on_limit(self, kind, utilization, status) -> None:
        message = limit_message(kind, utilization, status)
        if message:
            self._out(message)

    def on_usage(self, usage: TaskUsage) -> None:
        self.meter.add(usage)

    def on_confirm(self, summary: str) -> None:
        self._out(f"Spelunking asks: {summary}")
        asyncio.ensure_future(self._answer())

    async def _answer(self) -> None:
        try:
            reply = await asyncio.to_thread(self._ask, "Approve? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            reply = ""
        if self.manager is not None:
            self.manager.answer(str(reply).strip().lower() in ("y", "yes"))

    def on_confirm_done(self) -> None:
        pass

    def on_heard(self, text: str) -> None:
        pass

    # OverlaySink
    def caption(self, text: str, kind: str = "info") -> None:
        self._out(text)

    def annotate(self, shape, points, label, seconds) -> None:
        if label:
            self._out(f"  (points at: {label})")

    def clear_annotations(self) -> None:
        pass

    def cursor(self, x, y, click=False) -> None:
        pass

    def set_caption_style(self, text_color, background_color) -> None:
        pass


def flush_typeahead(stream=None) -> None:
    """Throw away whatever is already waiting at the terminal.

    With --once the terminal is often the app in front, so Spelunking's own typing
    can land in it. Without this, that typing would answer the next question.
    """
    stream = sys.stdin if stream is None else stream
    try:
        if stream.isatty():
            import termios

            termios.tcflush(stream.fileno(), termios.TCIFLUSH)
    except (AttributeError, ImportError, OSError, ValueError):
        pass


def ask_at_terminal(prompt: str) -> str:
    """Ask the person at the terminal, ignoring anything typed before the question."""
    flush_typeahead()
    return input(prompt)


async def once(
    config: Config,
    text: str,
    *,
    controller: Controller,
    screen: Screen,
    make_brain: BrainMaker,
    out: Callable[[str], None] = print,
    ask: Callable[[str], str] = ask_at_terminal,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    make_tap: Callable[[InputArbiter], object] | None = None,
    log: Callable[[str], None] | None = None,
) -> int:
    printer = _Printer(out, ask)
    loop = asyncio.get_running_loop()
    arbiter: InputArbiter | None = None

    def on_busy(busy: bool) -> None:
        if arbiter is not None:
            arbiter.set_acting(busy)

    manager = SessionManager(config, controller, screen, printer, printer, make_brain,
                             log=log, sleep=sleep, on_busy=on_busy)
    printer.manager = manager

    def kill() -> None:  # called on the tap thread
        manager.kill()
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(manager.stop()))

    tap = None
    if make_tap is not None:
        arbiter = InputArbiter(parse_combo(config.hotkey), on_user_activity=manager.user_active,
                               on_kill=kill, on_hotkey=lambda: None, esc_window_s=config.esc_window_s)
        tap = make_tap(arbiter)
        if not tap.start():
            out("Error: Spelunking cannot watch your input, so it will not act.")
            return 1
    try:
        if not await manager.submit(text):
            return 1
        await printer.finished.wait()
        if printer.meter.tasks:
            if log is not None:
                log(printer.meter.log_line())
            line = printer.meter.text()
            if line:
                out(line)
        return 0 if printer.ok else 1
    finally:
        if tap is not None:
            tap.stop()
        await manager.close()


def main(config: Config, text: str, policy: SignInPolicy) -> int:
    policy = required(policy)
    if sys.platform != "darwin":
        print("spelunking --once needs a Mac.")
        return 1
    from .mac import perms
    from .mac.capture import QuartzScreen
    from .mac.input import QuartzController
    from .mac.tap import EventTap
    from .sdk_brain import AgentSdkBrain

    missing = perms.missing()
    if missing:
        perms.request(missing)
        print(permissions_message(missing))
        return 1
    log = open_log()

    def make_brain(cfg, runner, listener, prompt):
        return AgentSdkBrain(cfg, runner, listener, prompt, policy=policy, log=log)

    try:
        return asyncio.run(once(config, text, controller=QuartzController(), screen=QuartzScreen(config),
                                make_brain=make_brain, make_tap=lambda arbiter: EventTap(arbiter, log=log),
                                log=log))
    except KeyboardInterrupt:
        return 130
