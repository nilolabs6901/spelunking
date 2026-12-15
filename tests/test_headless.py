import asyncio

from spelunking.brain import ScriptedBrain
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.geometry import ScreenGeometry
from spelunking.headless import once
from spelunking.screen import FakeScreen
from spelunking.usage import TaskUsage

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)


async def instant(_seconds):
    await asyncio.sleep(0)


def run_script(steps, answers=(), **kw):
    lines = []
    controller = FakeController()
    replies = list(answers)
    code = asyncio.run(once(
        Config(), "go", controller=controller, screen=FakeScreen(GEO),
        make_brain=lambda config, runner, listener, prompt: ScriptedBrain(runner, listener, {"go": steps}),
        out=lines.append, ask=lambda question: replies.pop(0), sleep=instant, **kw,
    ))
    return code, lines, controller


def test_once_prints_captions_and_actions_and_succeeds():
    code, lines, controller = run_script([("say", {"text": "Opening Safari."}), ("screenshot", {}),
                                          ("click", {"x": 640, "y": 360})])
    assert code == 0
    assert "Opening Safari." in lines
    assert any("click" in line for line in lines)
    assert ("click", 960.0, 540.0, "left", 1, frozenset()) in controller.calls


def test_once_never_prints_typed_text():
    code, lines, _ = run_script([("screenshot", {}), ("type_text", {"text": "hunter2 secret"})])
    assert code == 0 and not any("hunter2" in line for line in lines)


def test_once_asks_at_the_terminal_before_a_confirmed_step():
    code, lines, _ = run_script([("confirm", {"summary": "Send the email?"})], answers=["y"])
    assert code == 0
    code, lines, _ = run_script([("confirm", {"summary": "Send the email?"})], answers=["n"])
    assert code == 0 and any("Send the email?" in line for line in lines)


def test_once_reports_a_brain_that_cannot_start():
    class Broken(ScriptedBrain):
        async def start(self):
            self.listener.on_error("Claude Code is not signed in.")
            raise RuntimeError("no sign-in")

    lines = []
    code = asyncio.run(once(
        Config(), "go", controller=FakeController(), screen=FakeScreen(GEO),
        make_brain=lambda config, runner, listener, prompt: Broken(runner, listener, {}),
        out=lines.append, ask=lambda q: "n", sleep=instant,
    ))
    assert code == 1 and any("not signed in" in line for line in lines)


def test_typing_that_landed_in_the_terminal_cannot_answer_the_next_question():
    # With --once the terminal is often the app in front, so Spelunking's own typing
    # can end up waiting there. It must not be read as "y" when Spelunking asks.
    import os
    import pty
    import select

    from spelunking import headless

    master, slave = pty.openpty()
    try:
        os.write(master, b"y\n")
        assert select.select([slave], [], [], 2.0)[0], "the typed line never arrived"
        with os.fdopen(os.dup(slave), "r") as stream:
            headless.flush_typeahead(stream)
        assert not select.select([slave], [], [], 0.2)[0]
    finally:
        os.close(master)
        os.close(slave)


def test_once_clears_the_terminal_before_it_asks(monkeypatch):
    import inspect

    from spelunking import headless

    order = []
    monkeypatch.setattr(headless, "flush_typeahead", lambda stream=None: order.append("flush"))
    monkeypatch.setattr("builtins.input", lambda prompt="": order.append("ask") or "n")
    assert inspect.signature(headless.once).parameters["ask"].default is headless.ask_at_terminal
    assert headless.ask_at_terminal("Approve? [y/N] ") == "n"
    assert order == ["flush", "ask"]


def test_the_one_shot_run_builds_a_session_that_asks_the_policy_first(monkeypatch):
    import sys
    import types

    import pytest

    from fakes import FakePolicy, RecordingListener, forbid_real_sessions
    from spelunking import headless
    from spelunking.gate import Gate
    from spelunking.policy import SignInRefused
    from spelunking.tools import NullOverlay, ToolRunner

    import spelunking.mac

    forbid_real_sessions(monkeypatch)
    for name, attrs in (("capture", {"QuartzScreen": lambda *a, **k: None}),
                        ("input", {"QuartzController": lambda *a, **k: None}),
                        ("tap", {"EventTap": lambda *a, **k: None}),
                        ("perms", {"missing": lambda: [], "request": lambda names: None})):
        module = types.ModuleType(f"spelunking.mac.{name}")
        for attr, value in attrs.items():
            setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, f"spelunking.mac.{name}", module)
        # `from .mac import perms` reads the attribute first, so stand in there too.
        monkeypatch.setattr(spelunking.mac, name, module, raising=False)
    monkeypatch.setattr(headless.sys, "platform", "darwin")
    made = {}

    async def fake_once(config, text, *, make_brain, **kw):
        made["make_brain"] = make_brain
        return 0

    monkeypatch.setattr(headless, "once", fake_once)
    policy = FakePolicy()
    policy.refuse_start = "not on this copy"
    assert headless.main(Config(), "open Safari", policy=policy) == 0
    runner = ToolRunner(FakeController(), FakeScreen(GEO), Gate(), NullOverlay(), None, Config(),
                        opener=lambda kind, value: None)
    listener = RecordingListener()
    brain = made["make_brain"](Config(), runner, listener, "PROMPT")
    with pytest.raises(SignInRefused):
        asyncio.run(brain.start())
    assert policy.calls and policy.calls[0][0] == "before_start"
    assert listener.errors == ["not on this copy"]


def test_once_ends_with_what_the_task_used():
    class Metered(ScriptedBrain):
        async def _run(self, text):
            self.listener.on_usage(TaskUsage(0.002, 6100, "test label"))
            await super()._run(text)

    lines = []
    code = asyncio.run(once(
        Config(), "go", controller=FakeController(), screen=FakeScreen(GEO),
        make_brain=lambda config, runner, listener, prompt: Metered(runner, listener, {"go": [("say", {"text": "Done."})]}),
        out=lines.append, sleep=instant,
    ))
    assert code == 0 and lines[-1] == "Last task about $0.002 · $0.002 since launch · test label"


def test_once_prints_no_usage_line_when_nothing_was_reported():
    code, lines, _ = run_script([("say", {"text": "Done."})])
    assert code == 0 and not any("Last task" in line for line in lines)


def test_the_one_shot_run_cannot_start_without_a_policy(monkeypatch):
    import pytest

    from spelunking import headless

    monkeypatch.setattr(headless.sys, "platform", "linux")  # it would stop here, before any session
    with pytest.raises(TypeError):
        headless.main(Config(), "open Safari")
    with pytest.raises(TypeError, match="sign-in policy"):
        headless.main(Config(), "open Safari", None)
