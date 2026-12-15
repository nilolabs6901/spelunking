import asyncio

import pytest

from fakes import FakeBrain, RecordingListener, RecordingOverlay, SlowTyper
from helpers import run
from spelunking.brain import ScriptedBrain, SessionError
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.geometry import ScreenGeometry
from spelunking.screen import FakeScreen
from spelunking.session import Session

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)


async def instant(_seconds):
    await asyncio.sleep(0)


class Rig:
    def __init__(self, brain_factory=None, sleep=instant):
        self.ctl = FakeController()
        self.screen = FakeScreen(GEO)
        self.overlay = RecordingOverlay()
        self.listener = RecordingListener()
        self.opened = []
        self.session = Session(
            Config(), self.ctl, self.screen, self.overlay, self.listener,
            brain_factory or FakeBrain,
            opener=lambda kind, value: self.opened.append((kind, value)),
            sleep=sleep,
        )

    @property
    def brain(self):
        return self.session.brain


def test_session_builds_brain_with_prompt_and_runner():
    rig = Rig()
    assert "1280x720" in rig.brain.system_prompt
    assert rig.brain.runner is rig.session.runner
    run(rig.session.start())
    assert rig.brain.started


def test_submit_runs_script_through_tools():
    script = {"open calc": [("screenshot", {}), ("open_app", {"name": "Calculator"}),
                           ("click", {"x": 640, "y": 360})]}
    rig = Rig(lambda runner, listener, prompt: ScriptedBrain(runner, listener, script))

    async def go():
        await rig.session.start()
        await rig.session.submit("open calc")
        await rig.brain.wait()

    run(go())
    assert rig.opened == [("app", "Calculator")]
    assert ("click", 960.0, 540.0, "left", 1, frozenset()) in rig.ctl.calls
    assert [name for name, _ in rig.listener.tools] == ["screenshot", "open_app", "click"]
    assert rig.listener.done and rig.listener.done[-1][0] is True
    assert rig.listener.states[-1] == "idle"


def test_submit_resets_a_killed_gate():
    rig = Rig()
    rig.session.gate.kill()
    run(rig.session.submit("go on"))
    assert not rig.session.gate.killed and rig.brain.sent == ["go on"]


def test_stop_kills_gate_interrupts_and_releases():
    async def forever(_seconds):
        await asyncio.Event().wait()

    script = {"hang": [("wait", {"seconds": 5})]}
    rig = Rig(lambda runner, listener, prompt: ScriptedBrain(runner, listener, script), sleep=forever)

    async def go():
        await rig.session.start()
        await rig.session.submit("hang")
        await asyncio.sleep(0.01)
        assert rig.brain.busy
        await asyncio.wait_for(rig.session.stop(), 1)

    run(go())
    assert rig.session.gate.killed and not rig.brain.busy
    assert ("release_all",) in rig.ctl.calls
    assert rig.listener.states[-1] == "stopped"


class SlowToStop(FakeBrain):
    """A brain that lets go of its task only when the test says so."""

    def __init__(self, *args):
        super().__init__(*args)
        self.let_go = None
        self.failure = None

    async def interrupt(self):
        self.interrupts += 1
        if self.let_go is None:
            self.let_go = asyncio.Event()
        await self.let_go.wait()
        self.busy = False


def test_an_instruction_waits_for_a_stop_that_is_still_in_progress():
    rig = Rig(SlowToStop)

    async def go():
        await rig.session.submit("delete the folder")
        stop = asyncio.create_task(rig.session.stop())
        await asyncio.sleep(0.01)
        following = asyncio.create_task(rig.session.submit("open Safari"))
        await asyncio.sleep(0.01)
        # Claude has not let go of the stopped task: the gate stays shut and nothing new is sent.
        assert rig.session.gate.killed and rig.brain.sent == ["delete the folder"]
        assert "stopped" not in rig.listener.states
        rig.brain.let_go.set()
        await asyncio.wait_for(asyncio.gather(stop, following), 1)
        return following.result()

    assert run(go()) is True
    assert rig.brain.sent == ["delete the folder", "open Safari"] and not rig.session.gate.killed
    assert rig.listener.states[-1] == "stopped", "the stop is reported before the new instruction starts"


def test_an_instruction_that_was_waiting_is_dropped_by_a_second_stop():
    rig = Rig(SlowToStop)

    async def go():
        await rig.session.submit("delete the folder")
        first_stop = asyncio.create_task(rig.session.stop())
        await asyncio.sleep(0.01)
        following = asyncio.create_task(rig.session.submit("open Safari"))
        await asyncio.sleep(0.01)
        second_stop = asyncio.create_task(rig.session.stop())  # after the instruction: it wins
        await asyncio.sleep(0.01)
        rig.brain.let_go.set()
        await asyncio.wait_for(asyncio.gather(first_stop, second_stop, following), 1)
        return following.result()

    assert run(go()) is False
    assert rig.brain.sent == ["delete the folder"] and rig.session.gate.killed
    assert rig.listener.states[-1] == "stopped"


def test_a_session_whose_brain_has_failed_is_never_armed_again():
    rig = Rig(SlowToStop)
    rig.brain.failure = "Claude Code exited unexpectedly."
    rig.session.gate.kill()
    with pytest.raises(SessionError, match="exited unexpectedly"):
        run(rig.session.submit("open Safari"))
    assert rig.session.gate.killed and rig.brain.sent == []


def test_stop_phrase_halts_running_task():
    rig = Rig()
    run(rig.session.submit("open Safari"))
    run(rig.session.submit("Stop.", source="voice"))
    assert rig.session.gate.killed and rig.brain.interrupts == 1
    assert rig.brain.sent == ["open Safari"]
    assert rig.listener.states[-1] == "stopped"


def test_stop_phrase_typed_also_halts():
    rig = Rig()
    run(rig.session.submit("open Safari"))
    run(rig.session.submit("stop", source="typed"))
    assert rig.session.gate.killed and rig.brain.sent == ["open Safari"]


def test_stop_denies_pending_confirm():
    rig = Rig()

    async def go():
        task = asyncio.create_task(rig.session.ask("Send the email to Dana"))
        await asyncio.sleep(0)
        assert rig.listener.confirms == ["Send the email to Dana"]
        await rig.session.stop()
        return await asyncio.wait_for(task, 1)

    approved, note = run(go())
    assert approved is False and "stopped" in note.lower()
    assert rig.listener.confirm_done == 1


def test_confirm_is_denied_at_once_when_already_stopped():
    rig = Rig()
    rig.session.gate.kill()
    approved, _ = run(asyncio.wait_for(rig.session.ask("Delete it"), 1))
    assert approved is False and rig.listener.confirms == []


def test_voice_yes_no_answers_pending_confirm():
    rig = Rig()

    async def answer(text):
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        await rig.session.submit(text, source="voice")
        return await asyncio.wait_for(task, 1)

    assert run(answer("Yes, go ahead."))[0] is True
    assert run(answer("no"))[0] is False
    assert rig.brain.sent == [] and not rig.session.gate.killed


def test_cancel_during_confirm_denies_without_stopping():
    rig = Rig()

    async def go():
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        await rig.session.submit("cancel", source="voice")
        return await asyncio.wait_for(task, 1)

    assert run(go())[0] is False
    assert not rig.session.gate.killed and rig.brain.interrupts == 0


def test_other_text_during_confirm_denies_then_steers():
    rig = Rig()

    async def go():
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        await rig.session.submit("actually open Notes")
        return await asyncio.wait_for(task, 1)

    approved, note = run(go())
    assert approved is False and "open Notes" in note
    assert rig.brain.sent == ["actually open Notes"]


def test_button_answer_resolves_confirm():
    rig = Rig()

    async def go():
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        rig.session.answer_confirm(True)
        return await asyncio.wait_for(task, 1)

    assert run(go()) == (True, "")
    rig.session.answer_confirm(True)  # nothing pending: harmless


def test_empty_or_noise_text_is_ignored():
    rig = Rig()
    for text, source in (("", "typed"), ("   ", "typed"), ("[BLANK_AUDIO]", "voice"),
                         ("(keyboard clicking)", "voice"), ("Thank you.", "voice")):
        run(rig.session.submit(text, source=source))
    assert rig.brain.sent == [] and rig.listener.heard == []


def test_typed_text_keeps_brackets_and_voice_is_reported_as_heard():
    rig = Rig()
    run(rig.session.submit("rename it to report (final)"))
    run(rig.session.submit(" open  Safari ", source="voice"))
    assert rig.brain.sent == ["rename it to report (final)", "open Safari"]
    assert rig.listener.heard == ["open Safari"]


def test_steer_while_busy_calls_send_again():
    rig = Rig()
    run(rig.session.submit("open Safari"))
    run(rig.session.submit("no, Chrome"))
    assert rig.brain.sent == ["open Safari", "no, Chrome"]


def test_close_stops_the_brain():
    rig = Rig()
    run(rig.session.close())
    assert rig.brain.stopped and rig.session.gate.killed


def test_scripted_brain_can_speak_between_steps():
    script = {"tour": [("say", {"text": "Hello."}), ("screenshot", {})]}
    rig = Rig(lambda runner, listener, prompt: ScriptedBrain(runner, listener, script))

    async def go():
        await rig.session.start()
        await rig.session.submit("tour")
        await rig.brain.wait()

    run(go())
    assert rig.listener.texts == ["Hello."]
    assert [name for name, _ in rig.listener.tools] == ["screenshot"]
    assert rig.brain.failure is None


def _answer_confirm_by_text(rig, text, source):
    async def go():
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        await rig.session.submit(text, source=source)
        return await asyncio.wait_for(task, 1)

    return run(go())


def test_a_reply_that_only_starts_with_yes_denies_and_is_passed_on():
    replies = ("sure, but not to Bob", "yes but change the subject first")
    for source in ("typed", "voice"):
        rig = Rig()
        for text in replies:
            approved, note = _answer_confirm_by_text(rig, text, source)
            assert approved is False, (text, source)
            assert text in note
        assert rig.brain.sent == list(replies)


def test_a_yes_word_in_front_of_a_no_is_still_a_plain_no():
    rig = Rig()
    approved, note = _answer_confirm_by_text(rig, "ok don't send it yet", "voice")
    assert approved is False and note == "", "a plain no: nothing is passed on with it"
    assert rig.brain.sent == []


def test_okay_stop_during_a_confirm_stops_the_task():
    rig = Rig()
    approved, _ = _answer_confirm_by_text(rig, "Okay, stop.", "voice")
    assert approved is False
    assert rig.session.gate.killed and rig.brain.interrupts == 1 and rig.brain.sent == []


def test_a_no_followed_by_a_new_instruction_denies_and_passes_it_on():
    rig = Rig()
    approved, note = _answer_confirm_by_text(rig, "no, send it to Bob instead", "typed")
    assert approved is False and "Bob" in note
    assert rig.brain.sent == ["no, send it to Bob instead"] and not rig.session.gate.killed


def scripted(script):
    return lambda runner, listener, prompt: ScriptedBrain(runner, listener, script)


def clicks(rig):
    return [(call[1], call[2]) for call in rig.ctl.calls if call[0] == "click"]


def test_the_first_action_of_a_session_works_on_the_view_sent_with_the_instruction():
    rig = Rig(scripted({"go": [("click", {"x": 100, "y": 100})]}))

    async def go():
        await rig.session.start()
        await rig.session.submit("go")
        await rig.brain.wait()

    run(go())
    assert clicks(rig) == [(150.0, 150.0)]


def test_a_follow_up_acts_on_a_view_taken_for_it():
    rig = Rig(scripted({"first": [("click", {"x": 100, "y": 100, "observe": False})],
                        "second": [("click", {"x": 200, "y": 200, "observe": False})]}))

    async def go():
        await rig.session.start()
        await rig.session.submit("first")
        await rig.brain.wait()
        await rig.session.submit("second")
        await rig.brain.wait()

    run(go())
    assert clicks(rig) == [(150.0, 150.0), (300.0, 300.0)] and rig.screen.captures == 2


def test_without_a_view_the_first_action_is_still_refused():
    rig = Rig(scripted({"go": [("click", {"x": 100, "y": 100})]}))
    rig.screen.capture = lambda: 1 / 0

    async def go():
        await rig.session.start()
        await rig.session.submit("go")
        await rig.brain.wait()

    run(go())
    assert clicks(rig) == [] and rig.brain.results[0][1]["is_error"]


def test_a_follow_up_that_got_no_view_is_refused_until_claude_looks():
    # The picture for the second instruction cannot be taken. What Claude saw
    # for the first one is then out of date, however recent it is.
    rig = Rig(scripted({
        "first": [("click", {"x": 100, "y": 100, "observe": False})],
        "second": [("click", {"x": 200, "y": 200, "observe": False}), ("screenshot", {}),
                   ("click", {"x": 200, "y": 200, "observe": False})],
    }))

    async def go():
        await rig.session.start()
        await rig.session.submit("first")
        await rig.brain.wait()
        real, failed = rig.screen.capture, []

        def once_broken():
            if not failed:
                failed.append(True)
                raise OSError("no picture this time")
            return real()

        rig.screen.capture = once_broken
        await rig.session.submit("second")
        await rig.brain.wait()

    run(go())
    (_, first), (_, refused), (_, looked), (_, second) = rig.brain.results
    assert not first["is_error"] and not looked["is_error"] and not second["is_error"]
    assert refused["is_error"] and "out of date" in refused["content"][0]["text"]
    assert clicks(rig) == [(150.0, 150.0), (300.0, 300.0)]


def test_a_new_instruction_cuts_short_what_is_being_typed():
    typer = SlowTyper()
    session = Session(Config(), typer, FakeScreen(GEO), RecordingOverlay(), RecordingListener(), FakeBrain,
                      opener=lambda kind, value: None, sleep=instant)

    async def go():
        await session.submit("write the letter")
        await session.runner.call("screenshot", {})  # Claude looks, then starts to type
        typing = asyncio.create_task(session.runner.call("type_text", {"text": "x" * 3000}))
        while typer.typed < 20 and not typing.done():
            await asyncio.sleep(0.001)
        assert not typing.done(), "the typing never started"
        await session.submit("use the other window")
        return await asyncio.wait_for(typing, 2)

    result = run(go())
    assert result["is_error"] and "part of it may" in result["content"][0]["text"]
    assert typer.typed < 3000


def test_the_instruction_after_a_stop_gets_a_new_view_of_its_own():
    rig = Rig(scripted({"look": [("screenshot", {})], "act": [("click", {"x": 100, "y": 100, "observe": False})]}))

    async def go():
        await rig.session.start()
        await rig.session.submit("look")
        await rig.brain.wait()
        await rig.session.stop()
        before = rig.screen.captures
        await rig.session.submit("act")
        await rig.brain.wait()
        return before

    before = run(go())
    assert clicks(rig) == [(150.0, 150.0)] and rig.screen.captures == before + 1


def test_after_a_plain_no_nothing_else_is_done_until_the_next_instruction():
    script = {"send": [("confirm", {"summary": "Send it"}), ("key", {"keys": "cmd+w"}),
                       ("click", {"x": 100, "y": 100})],
              "again": [("click", {"x": 200, "y": 200, "observe": False})]}
    rig = Rig(scripted(script))

    async def go():
        await rig.session.start()
        await rig.session.submit("send")
        while not rig.session.confirm_pending:
            await asyncio.sleep(0)
        rig.session.answer_confirm(False)
        await rig.brain.wait()
        assert rig.session.gate.denied and rig.ctl.calls == []
        await rig.session.submit("again")
        await rig.brain.wait()

    run(go())
    assert clicks(rig) == [(300.0, 300.0)] and not rig.session.gate.denied


def test_a_no_in_the_words_people_use_blocks_what_follows():
    # The reply is a refusal and nothing more, however it is put. Nothing is
    # done after it, and it is not passed on to Claude as if it were a new task.
    for source in ("typed", "voice"):
        for reply in ("No, don't send it.", "don't send it", "not yet", "wait", "hold on",
                      "no, leave it", "cancel it", "No, no."):
            passed_on = []

            def brain(runner, listener, prompt):
                def steps(text):
                    passed_on.append(text)
                    if text == "send":
                        return [("confirm", {"summary": "Send it"}), ("key", {"keys": "cmd+w"})]
                    return [("key", {"keys": "cmd+w"})]

                return ScriptedBrain(runner, listener, steps)

            rig = Rig(brain)

            async def go():
                await rig.session.start()
                await rig.session.submit("send")
                while not rig.session.confirm_pending:
                    await asyncio.sleep(0)
                await rig.session.submit(reply, source)
                await rig.brain.wait()

            run(go())
            assert rig.session.gate.denied and not rig.session.gate.killed, (reply, source)
            assert rig.ctl.calls == [] and passed_on == ["send"], (reply, source)


def test_a_no_said_again_keeps_the_block_and_is_not_passed_on():
    passed_on = []

    def brain(runner, listener, prompt):
        def steps(text):
            passed_on.append(text)
            return [("confirm", {"summary": "Send it"})] if text == "send" else [("key", {"keys": "cmd+w"})]

        return ScriptedBrain(runner, listener, steps)

    rig = Rig(brain)

    async def go():
        await rig.session.start()
        await rig.session.submit("send")
        while not rig.session.confirm_pending:
            await asyncio.sleep(0)
        rig.session.answer_confirm(False)  # the Deny button
        await rig.brain.wait()
        for again in ("no", "No, don't.", "not yet"):  # said again, with nothing left to answer
            await rig.session.submit(again, "voice")
            await rig.brain.wait()
            assert rig.session.gate.denied, again
        await rig.session.submit("close the window")  # a real new instruction lifts it
        await rig.brain.wait()

    run(go())
    assert passed_on == ["send", "close the window"]
    assert [call[0] for call in rig.ctl.calls] == ["key"] and not rig.session.gate.denied


def test_a_no_with_nothing_asked_and_nothing_refused_is_an_instruction_like_any_other():
    rig = Rig()
    run(rig.session.submit("open Safari"))
    run(rig.session.submit("wait", "voice"))
    assert rig.brain.sent == ["open Safari", "wait"]


def test_never_mind_after_a_no_still_stops():
    rig = Rig(scripted({"send": [("confirm", {"summary": "Send it"})]}))

    async def go():
        await rig.session.start()
        await rig.session.submit("send")
        while not rig.session.confirm_pending:
            await asyncio.sleep(0)
        rig.session.answer_confirm(False)
        await rig.brain.wait()
        await rig.session.submit("never mind", "voice")

    run(go())
    assert rig.session.gate.killed and rig.listener.states[-1] == "stopped"


def test_a_no_said_with_a_new_instruction_lets_the_new_instruction_act():
    script = {"send": [("confirm", {"summary": "Send it to Dana"}), ("key", {"keys": "cmd+w"})],
              "send it to Bob instead": [("click", {"x": 200, "y": 200, "observe": False})]}
    rig = Rig(scripted(script))

    async def go():
        await rig.session.start()
        await rig.session.submit("send")
        while not rig.session.confirm_pending:
            await asyncio.sleep(0)
        await rig.session.submit("send it to Bob instead")
        await rig.brain.wait()

    run(go())
    assert clicks(rig) == [(300.0, 300.0)] and not rig.session.gate.denied


def test_a_question_cancelled_from_outside_is_taken_down():
    # When the session fails while Approve and Deny are showing, the panel must go.
    rig = Rig()

    async def go():
        task = asyncio.create_task(rig.session.ask("Send it"))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    run(go())
    assert rig.listener.confirms == ["Send it"] and rig.listener.confirm_done == 1
    assert not rig.session.confirm_pending
