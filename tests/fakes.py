"""Fakes shared by the tool, session and brain tests."""

from __future__ import annotations

import time

from spelunking.control import Aborted, FakeController
from spelunking.policy import SignInRefused


class RecordingOverlay:
    def __init__(self) -> None:
        self.captions = []
        self.annotations = []
        self.cursors = []
        self.cleared = 0
        self.styles = []

    def caption(self, text, kind="info"):
        self.captions.append((text, kind))

    def annotate(self, shape, points, label, seconds):
        self.annotations.append((shape, points, label, seconds))

    def clear_annotations(self):
        self.cleared += 1

    def cursor(self, x, y, click=False):
        self.cursors.append((x, y, click))

    def set_caption_style(self, text_color, background_color):
        self.styles.append((text_color, background_color))


class ScriptedConfirmer:
    def __init__(self, answers=None) -> None:
        self.answers = list(answers or [])
        self.asked = []

    async def ask(self, summary):
        self.asked.append(summary)
        return self.answers.pop(0) if self.answers else (True, "")


class RecordingListener:
    def __init__(self) -> None:
        self.states = []
        self.texts = []
        self.tools = []
        self.done = []
        self.errors = []
        self.limits = []
        self.confirms = []
        self.confirm_done = 0
        self.heard = []
        self.usage = []

    def on_state(self, state):
        self.states.append(state)

    def on_text(self, text):
        self.texts.append(text)

    def on_tool(self, name, args):
        self.tools.append((name, args))

    def on_done(self, ok, summary):
        self.done.append((ok, summary))

    def on_error(self, message):
        self.errors.append(message)

    def on_limit(self, kind, utilization, status):
        self.limits.append((kind, utilization, status))

    def on_confirm(self, summary):
        self.confirms.append(summary)

    def on_confirm_done(self):
        self.confirm_done += 1

    def on_heard(self, text):
        self.heard.append(text)

    def on_usage(self, usage):
        self.usage.append(usage)


class FakeBrain:
    def __init__(self, runner=None, listener=None, system_prompt="") -> None:
        self.runner = runner
        self.listener = listener
        self.system_prompt = system_prompt
        self.sent = []
        self.interrupts = 0
        self.started = False
        self.stopped = False
        self.busy = False

    async def start(self):
        self.started = True

    async def send(self, text):
        self.sent.append(text)
        self.busy = True

    async def interrupt(self):
        self.interrupts += 1
        self.busy = False

    async def stop(self):
        self.stopped = True


class SlowTyper(FakeController):
    """Types one character at a time and can be cut short, like the real controller."""

    def __init__(self) -> None:
        super().__init__()
        self.typed = 0
        self.running = False

    def type_text(self, text):
        self.running = True
        try:
            for _ in text:
                if self.should_abort is not None and self.should_abort():
                    raise Aborted()
                self.typed += 1
                time.sleep(0.001)
            self._record("type_text", text)
        finally:
            self.running = False


class FakePolicy:
    """Records what the brain asks of a sign-in policy. Set a field to make it refuse."""

    def __init__(self) -> None:
        self.calls = []
        self.refuse_start = None
        self.refuse_init = None
        self.stop_on_limit = None
        self.label = "test label"
        self.lines = []

    def before_start(self, environ, cli_path, log):
        self.calls.append(("before_start", dict(environ), cli_path))
        if self.refuse_start:
            raise SignInRefused(self.refuse_start)

    def on_init(self, init_data):
        self.calls.append(("on_init", init_data))
        if self.refuse_init:
            raise SignInRefused(self.refuse_init)

    def on_rate_limit(self, info):
        self.calls.append(("on_rate_limit", info))
        return self.stop_on_limit

    def billing_label(self):
        return self.label

    def check(self, environ, cli_path):
        return list(self.lines)


def forbid_real_sessions(monkeypatch) -> None:
    """Make sure a test that builds the real brain can never start Claude Code."""

    def refuse(options):
        raise AssertionError("a real Claude session must not start in a test")

    monkeypatch.setattr("spelunking.sdk_brain.ClaudeSDKClient", refuse)
    monkeypatch.setattr("spelunking.policy.auth_status", lambda cli: None)
