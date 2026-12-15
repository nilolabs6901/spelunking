import asyncio

from fakes import FakeBrain, RecordingListener, RecordingOverlay
from helpers import run
from spelunking.brain import ScriptedBrain
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.geometry import ScreenGeometry
from spelunking.manager import SessionManager, display_state
from spelunking.screen import FakeScreen

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)


async def instant(_seconds):
    await asyncio.sleep(0)


class Rig:
    def __init__(self, make_brain=None, config=None):
        self.listener = RecordingListener()
        self.ctl = FakeController()
        self.brains = []
        self.now = 100.0
        self.busy_changes = []
        self.make = make_brain or (lambda config, runner, listener, prompt: FakeBrain(runner, listener, prompt))
        self.manager = SessionManager(
            config or Config(), self.ctl, FakeScreen(GEO), RecordingOverlay(), self.listener, self._make,
            opener=lambda kind, value: None, clock=lambda: self.now, sleep=instant,
            on_busy=self.busy_changes.append,
        )

    def _make(self, config, runner, listener, prompt):
        brain = self.make(config, runner, listener, prompt)
        self.brains.append(brain)
        return brain


def test_first_submit_starts_a_session_and_sends():
    rig = Rig()
    assert run(rig.manager.submit("open Safari")) is True
    assert len(rig.brains) == 1 and rig.brains[0].started and rig.brains[0].sent == ["open Safari"]


def test_later_submits_reuse_the_session():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        await rig.manager.submit("two")

    run(go())
    assert len(rig.brains) == 1 and rig.brains[0].sent == ["one", "two"]


def test_holds_apply_to_the_current_and_to_future_sessions():
    rig = Rig()
    rig.manager.hold("bar")
    run(rig.manager.submit("one"))
    assert rig.manager.paused
    rig.manager.release("bar")
    assert not rig.manager.paused
    rig.manager.hold("bar")
    assert rig.manager.paused


def test_user_activity_and_kill_reach_the_gate():
    rig = Rig()
    rig.manager.user_active()  # no session yet: harmless
    rig.manager.kill()
    run(rig.manager.submit("one"))
    gate = rig.manager.session.gate
    rig.manager.user_active()
    assert gate.stale and rig.manager.paused
    rig.manager.kill()
    assert gate.killed


def test_stop_interrupts_the_brain_and_reports_stopped():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        await rig.manager.stop()

    run(go())
    assert rig.brains[0].interrupts == 1 and rig.listener.states[-1] == "stopped"
    run(rig.manager.stop())  # nothing running: harmless


def test_answer_resolves_a_pending_confirm():
    script = {"send it": [("confirm", {"summary": "Send the email?"})]}
    rig = Rig(lambda config, runner, listener, prompt: ScriptedBrain(runner, listener, script))

    async def go():
        await rig.manager.submit("send it")
        for _ in range(400):  # the instruction's view is taken on a worker thread first
            if rig.manager.confirming:
                break
            await asyncio.sleep(0.005)
        assert rig.manager.confirming
        rig.manager.answer(True)
        await rig.brains[0].wait()

    run(go())
    assert rig.listener.confirms == ["Send the email?"] and rig.listener.confirm_done == 1
    assert not rig.manager.confirming
    rig.manager.answer(False)  # nothing pending: harmless


def test_busy_changes_follow_the_brain():
    script = {"go": [("screenshot", {})]}
    rig = Rig(lambda config, runner, listener, prompt: ScriptedBrain(runner, listener, script))

    async def go():
        await rig.manager.submit("go")
        await rig.brains[0].wait()

    run(go())
    assert rig.busy_changes == [True, False]
    assert rig.manager.state == "idle"


def test_reap_closes_an_idle_session_only():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        rig.now += 1000
        await rig.manager.reap(300)  # the brain is still busy
        assert rig.manager.session is not None
        rig.brains[0].busy = False
        await rig.manager.reap(300)
        assert rig.manager.session is None and rig.brains[0].stopped
        await rig.manager.submit("two")

    run(go())
    assert len(rig.brains) == 2 and rig.brains[1].sent == ["two"]


def test_a_recent_session_is_not_reaped():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        rig.brains[0].busy = False
        rig.now += 100
        await rig.manager.reap(300)

    run(go())
    assert rig.manager.session is not None


class FailingStart(FakeBrain):
    async def start(self):
        self.listener.on_error("Claude Code is not signed in.")
        self.listener.on_state("error")
        raise RuntimeError("not signed in")


def test_failed_start_reports_and_leaves_no_session():
    rig = Rig(lambda config, runner, listener, prompt: FailingStart(runner, listener, prompt))
    assert run(rig.manager.submit("one")) is False
    assert rig.manager.session is None and "signed in" in rig.listener.errors[-1]
    assert run(rig.manager.submit("two")) is False
    assert len(rig.brains) == 2  # it tries again rather than staying broken


class DeadBrain(FakeBrain):
    failure = "Lost the connection to Claude."

    async def send(self, text):
        raise RuntimeError(self.failure)


def test_a_broken_session_is_replaced_on_the_next_instruction():
    made = []

    def make(config, runner, listener, prompt):
        brain = (FakeBrain if made else DeadBrain)(runner, listener, prompt)
        made.append(brain)
        return brain

    rig = Rig(make)

    async def go():
        await rig.manager.ensure()
        return await rig.manager.submit("try again")

    assert run(go()) is True
    assert len(made) == 2 and made[0].stopped and made[1].sent == ["try again"]


def test_new_settings_take_effect_on_the_next_instruction():
    seen = []

    def make(config, runner, listener, prompt):
        seen.append((config.model_tier, "Use Safari." in prompt))
        return FakeBrain(runner, listener, prompt)

    rig = Rig(make)

    async def go():
        await rig.manager.submit("one")
        rig.brains[0].busy = False
        rig.manager.set_config(Config(model_tier="smart", custom_instructions="Use Safari."))
        await rig.manager.submit("two")

    run(go())
    assert seen == [("fast", False), ("smart", True)] and rig.brains[0].stopped


def test_close_ends_the_session():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        await rig.manager.close()
        await rig.manager.close()

    run(go())
    assert rig.manager.session is None and rig.brains[0].stopped


def test_display_state():
    assert display_state("idle", False, False) == "idle"
    assert display_state("acting", False, False) == "acting"
    assert display_state("acting", True, False) == "paused"
    assert display_state("thinking", True, False) == "paused"
    assert display_state("acting", True, True) == "confirm"
    assert display_state("idle", True, False) == "idle"  # holding the bar while nothing runs is not a pause
    assert display_state("stopped", True, False) == "stopped"


class SlowStart(FakeBrain):
    """Takes a moment to start, like spawning Claude Code does."""

    async def start(self):
        await asyncio.sleep(0.02)
        self.started = True

    async def send(self, text):
        assert self.started, "an instruction reached the brain before it had started"
        await super().send(text)


def test_an_instruction_sent_while_the_session_is_still_starting_waits_for_it():
    # Pressing the hotkey warms a session up. Typing quickly must not race it.
    rig = Rig(lambda config, runner, listener, prompt: SlowStart(runner, listener, prompt))

    async def go():
        warm_up = asyncio.ensure_future(rig.manager.ensure())
        await asyncio.sleep(0)
        sent = await rig.manager.submit("open Safari")
        await warm_up
        return sent

    assert run(go()) is True
    assert len(rig.brains) == 1 and rig.brains[0].sent == ["open Safari"]
    assert rig.listener.errors == []


def test_a_second_caller_learns_when_the_start_it_waited_for_failed():
    made = []

    class SlowFailure(FakeBrain):
        async def start(self):
            await asyncio.sleep(0.02)
            self.listener.on_error("Claude Code is not signed in.")
            raise RuntimeError("no sign-in")

    def make(config, runner, listener, prompt):
        made.append(SlowFailure(runner, listener, prompt))
        return made[-1]

    rig = Rig(make)

    async def go():
        warm_up = asyncio.ensure_future(rig.manager.ensure())
        await asyncio.sleep(0)
        waiting = asyncio.ensure_future(rig.manager.ensure())
        return await warm_up, await waiting

    first, second = run(go())
    assert first is None and rig.manager.session is None
    assert second is None or second.brain is made[-1]


def test_a_stop_while_the_session_is_starting_drops_the_instruction():
    # Return, then Esc twice straight away: the instruction must not go ahead.
    rig = Rig(lambda config, runner, listener, prompt: SlowStart(runner, listener, prompt))

    async def go():
        sending = asyncio.ensure_future(rig.manager.submit("delete the folder"))
        await asyncio.sleep(0)  # the session is starting
        rig.manager.kill()  # what the tap thread does on Esc twice
        await rig.manager.stop()  # what the app then runs on the loop
        return await sending

    assert run(go()) is False
    assert rig.brains[0].sent == []
    assert rig.listener.states[-1] == "stopped"


def test_a_stop_before_any_session_exists_still_drops_the_instruction():
    rig = Rig()

    async def go():
        stamp = rig.manager.stop_count  # read when the instruction was typed
        rig.manager.kill()  # Esc twice lands before the instruction reaches the loop
        return await rig.manager.submit("delete the folder", stamp=stamp)

    assert run(go()) is False
    assert rig.brains == [] or rig.brains[0].sent == []


def test_an_instruction_typed_after_a_stop_goes_ahead():
    rig = Rig()

    async def go():
        await rig.manager.submit("one")
        rig.manager.kill()
        await rig.manager.stop()
        return await rig.manager.submit("two", stamp=rig.manager.stop_count)

    assert run(go()) is True
    assert rig.brains[0].sent == ["one", "two"]


def test_an_instruction_the_session_dropped_is_reported_as_not_sent():
    rig = Rig()

    async def go():
        await rig.manager.ensure()

        async def dropped(text, source="typed"):
            return False  # what a session answers when a later stop kept the instruction back

        rig.manager.session.submit = dropped
        return await rig.manager.submit("open Safari")

    assert run(go()) is False
