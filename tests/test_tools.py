import asyncio
import base64
import io

from PIL import Image

from fakes import RecordingOverlay, ScriptedConfirmer, SlowTyper
from helpers import FakeClock, run
from spelunking.config import Config
from spelunking.control import FakeController
from spelunking.gate import Gate
from spelunking.geometry import ScreenGeometry
from spelunking.keys import parse_combo
from spelunking.screen import FakeScreen
from spelunking.tools import TOOL_SPECS, ToolRunner


class Rig:
    def __init__(self, answers=None, ctl=None, **cfg):
        self.clock = FakeClock()
        self.geo = ScreenGeometry.fit(1920, 1080, 1920, 1080)
        self.ctl = ctl or FakeController()
        self.screen = FakeScreen(self.geo)
        self.gate = Gate(clock=self.clock, sleep=self.clock.sleep)
        self.gate.mark_fresh()  # as if Claude had just taken a screenshot
        self.overlay = RecordingOverlay()
        self.confirmer = ScriptedConfirmer(answers)
        self.log = []
        self.opened = []
        self.runner = ToolRunner(
            self.ctl, self.screen, self.gate, self.overlay, self.confirmer, Config(**cfg),
            opener=lambda kind, value: self.opened.append((kind, value)),
            sleep=self.clock.sleep, log=self.log.append,
        )

    def call(self, tool, /, **args):
        return run(self.runner.call(tool, args))


def images(result):
    return [c for c in result["content"] if c["type"] == "image"]


def text(result):
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


def test_every_spec_has_a_handler_and_an_object_schema():
    rig = Rig()
    names = [s.name for s in TOOL_SPECS]
    assert names == [
        "screenshot", "zoom", "click", "move", "drag", "scroll", "type_text", "key", "wait",
        "open_app", "open_url", "annotate", "clear_annotations", "confirm", "set_caption_style",
    ]
    for spec in TOOL_SPECS:
        assert spec.schema["type"] == "object" and "properties" in spec.schema
        assert spec.name in rig.runner.tool_names


def test_screenshot_returns_image_and_marks_fresh():
    rig = Rig()
    rig.gate.user_active()
    rig.clock.t += 5
    result = rig.call("screenshot")
    assert not result["is_error"]
    (img,) = images(result)
    assert img["mimeType"] == "image/jpeg"
    assert Image.open(io.BytesIO(base64.b64decode(img["data"]))).size == (1280, 720)
    assert "1280x720" in text(result)
    assert not rig.gate.stale


def test_click_converts_model_to_logical():
    rig = Rig()
    result = rig.call("click", x=640, y=360)
    assert not result["is_error"]
    assert ("click", 960.0, 540.0, "left", 1, frozenset()) in rig.ctl.calls
    assert rig.overlay.cursors[-1] == (960.0, 540.0, True)


def test_click_out_of_bounds_is_error():
    rig = Rig()
    result = rig.call("click", x=5000, y=10)
    assert result["is_error"] and "outside" in text(result)
    assert rig.ctl.calls == []


def test_click_observe_default_returns_screenshot_and_false_does_not():
    rig = Rig()
    assert len(images(rig.call("click", x=10, y=10))) == 1
    assert images(rig.call("click", x=10, y=10, observe=False)) == []
    assert rig.screen.captures == 1


def test_double_click_and_modifiers_pass_through():
    rig = Rig()
    rig.call("click", x=100, y=100, button="right", count=2, modifiers="cmd+shift")
    assert rig.ctl.calls[-1] == ("click", 150.0, 150.0, "right", 2, frozenset({"cmd", "shift"}))


def test_bad_button_count_or_modifier_is_error():
    rig = Rig()
    assert rig.call("click", x=1, y=1, button="thumb")["is_error"]
    assert rig.call("click", x=1, y=1, count=9)["is_error"]
    assert rig.call("click", x=1, y=1, modifiers="hyper")["is_error"]
    assert rig.ctl.calls == []


def test_actions_refused_as_stale_until_screenshot():
    rig = Rig()
    rig.gate.user_active()
    rig.clock.t += 5
    refused = rig.call("click", x=10, y=10)
    assert refused["is_error"] and "new screenshot" in text(refused)
    assert rig.ctl.calls == []
    rig.call("screenshot")
    assert not rig.call("click", x=10, y=10)["is_error"]
    assert len(rig.ctl.calls) == 1


def test_user_activity_during_an_action_skips_the_auto_screenshot_and_stays_stale():
    rig = Rig()
    rig.ctl.on_call = lambda name: rig.gate.user_active()
    result = rig.call("click", x=10, y=10)
    assert not result["is_error"] and images(result) == []
    assert "took control" in text(result) and rig.gate.stale
    rig.ctl.on_call = None
    rig.clock.t += 5
    assert rig.call("key", keys="Return")["is_error"]


def test_killed_gate_refuses_actions_and_screenshots():
    rig = Rig()
    rig.gate.kill()
    for name, args in (("click", {"x": 1, "y": 1}), ("screenshot", {}), ("type_text", {"text": "hi"})):
        result = rig.call(name, **args)
        assert result["is_error"] and "Stopped by the user" in text(result)
    assert rig.ctl.calls == [] and rig.screen.captures == 0


def test_type_text_sends_text_and_log_omits_content():
    rig = Rig()
    secret = "hunter2 is my password"
    result = rig.call("type_text", text=secret)
    assert not result["is_error"]
    assert ("type_text", secret) in rig.ctl.calls
    assert rig.log and all(secret not in line and "hunter2" not in line for line in rig.log)
    assert secret not in text(result)


def test_type_text_rejects_empty_and_non_string():
    rig = Rig()
    assert rig.call("type_text", text="")["is_error"]
    assert rig.call("type_text", text=5)["is_error"]
    assert rig.ctl.calls == []


def test_key_parses_combo_and_bad_combo_is_error():
    rig = Rig()
    assert not rig.call("key", keys="cmd+s")["is_error"]
    assert rig.ctl.calls[-1] == ("key", parse_combo("cmd+s"), 1)
    rig.call("key", keys="Tab", repeat=4, observe=False)
    assert rig.ctl.calls[-1] == ("key", parse_combo("tab"), 4)
    before = len(rig.ctl.calls)
    assert rig.call("key", keys="cmd+nope")["is_error"]
    assert rig.call("key", keys="a", repeat=500)["is_error"]
    assert len(rig.ctl.calls) == before


def test_scroll_direction_maps_to_deltas():
    rig = Rig()
    rig.call("scroll", x=640, y=360, direction="down", amount=3)
    assert rig.ctl.calls[-1] == ("scroll", 960.0, 540.0, 0, -3)
    rig.call("scroll", x=640, y=360, direction="up")
    assert rig.ctl.calls[-1] == ("scroll", 960.0, 540.0, 0, 3)
    rig.call("scroll", x=640, y=360, direction="left", amount=3)
    assert rig.ctl.calls[-1] == ("scroll", 960.0, 540.0, -3, 0)
    rig.call("scroll", x=640, y=360, direction="right", amount=2)
    assert rig.ctl.calls[-1] == ("scroll", 960.0, 540.0, 2, 0)
    assert rig.call("scroll", x=1, y=1, direction="sideways")["is_error"]


def test_drag_and_move_convert_both_points():
    rig = Rig()
    rig.call("drag", x0=0, y0=0, x1=640, y1=360)
    assert rig.ctl.calls[-1] == ("drag", 0.0, 0.0, 960.0, 540.0, "normal")
    rig.call("move", x=1279, y=719)
    name, x, y, speed = rig.ctl.calls[-1]
    assert name == "move" and x < 1920 and y < 1080 and speed == "normal"
    assert rig.call("drag", x0=0, y0=0, x1=9999, y1=0)["is_error"]


def test_mouse_speed_comes_from_config():
    rig = Rig(mouse_speed="slow")
    rig.call("move", x=10, y=10)
    assert rig.ctl.calls[-1][-1] == "slow"


def test_wait_is_capped_at_ten_seconds():
    rig = Rig()
    start = rig.clock.t
    result = rig.call("wait", seconds=600)
    assert not result["is_error"] and len(images(result)) == 1
    assert 10.0 <= rig.clock.t - start < 11.0


def test_open_app_calls_opener_and_rejects_dash_names():
    rig = Rig()
    assert not rig.call("open_app", name="Calculator")["is_error"]
    assert rig.opened == [("app", "Calculator")]
    assert rig.call("open_app", name="-e")["is_error"]
    assert rig.call("open_app", name="  ")["is_error"]
    assert rig.opened == [("app", "Calculator")]


def test_open_app_failure_is_reported():
    rig = Rig()

    def boom(kind, value):
        raise RuntimeError("Unable to find application named 'Nope'")

    rig.runner.opener = boom
    result = rig.call("open_app", name="Nope")
    assert result["is_error"] and "Nope" in text(result)


def test_open_url_allows_http_only():
    rig = Rig()
    assert not rig.call("open_url", url="https://example.com/a?b=1")["is_error"]
    assert rig.opened == [("url", "https://example.com/a?b=1")]
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "example.com", "x-apple.systempreferences:", ""):
        assert rig.call("open_url", url=bad)["is_error"]
    assert len(rig.opened) == 1


def test_zoom_uses_region_and_does_not_clear_stale():
    rig = Rig()
    rig.gate.user_active()
    rig.clock.t += 5
    result = rig.call("zoom", x0=100, y0=100, x1=300, y1=200)
    assert not result["is_error"] and len(images(result)) == 1
    assert rig.screen.regions == [(150, 150, 450, 300)]
    assert rig.gate.stale
    assert rig.call("zoom", x0=5000, y0=5000, x1=6000, y1=6000)["is_error"]


def test_annotate_converts_points_and_validates_shape():
    rig = Rig()
    assert not rig.call("annotate", shape="circle", x=640, y=360, label="Click here")["is_error"]
    shape, points, label, seconds = rig.overlay.annotations[-1]
    assert shape == "circle" and points[:2] == (960.0, 540.0) and label == "Click here" and seconds == 6.0
    assert not rig.call("annotate", shape="box", x=0, y=0, x2=640, y2=360, seconds=3)["is_error"]
    assert rig.overlay.annotations[-1][1] == (0.0, 0.0, 960.0, 540.0)
    assert rig.call("annotate", shape="blob", x=1, y=1)["is_error"]
    assert rig.call("annotate", shape="box", x=1, y=1)["is_error"]
    assert rig.call("annotate", shape="label", x=1, y=1)["is_error"]
    assert rig.ctl.calls == []
    rig.call("clear_annotations")
    assert rig.overlay.cleared == 1


def test_annotate_is_allowed_while_stale():
    rig = Rig()
    rig.gate.user_active()
    rig.clock.t += 5
    assert not rig.call("annotate", shape="circle", x=10, y=10)["is_error"]


def test_confirm_returns_approved_or_denied_text():
    rig = Rig(answers=[(True, ""), (False, "not that one")])
    ok = rig.call("confirm", summary="Send the email to Dana")
    assert not ok["is_error"] and "Approved" in text(ok) and len(images(ok)) == 1
    no = rig.call("confirm", summary="Delete 3 files")
    assert "Denied" in text(no) and "not that one" in text(no) and images(no) == []
    assert rig.confirmer.asked == ["Send the email to Dana", "Delete 3 files"]
    assert rig.call("confirm", summary="  ")["is_error"]


def test_set_caption_style_validates_colors():
    rig = Rig()
    assert not rig.call("set_caption_style", text_color="#FFCC00", background_color="navy")["is_error"]
    assert rig.overlay.styles == [("#FFCC00", "navy")]
    assert rig.call("set_caption_style", text_color="url(javascript:1)")["is_error"]
    assert rig.call("set_caption_style")["is_error"]


def test_unknown_tool_and_missing_args_are_errors():
    rig = Rig()
    assert rig.call("format_disk")["is_error"]
    assert rig.call("click", x=5)["is_error"]
    assert rig.call("click", x="left", y="top")["is_error"]
    assert rig.call("click", x=True, y=False)["is_error"]
    assert rig.ctl.calls == []


def test_controller_exception_becomes_error_and_releases():
    rig = Rig()
    rig.ctl.fail_on = "drag"
    result = rig.call("drag", x0=0, y0=0, x1=10, y1=10)
    assert result["is_error"] and "drag failed" in text(result)
    assert ("release_all",) in rig.ctl.calls


def test_action_aborted_mid_motion_reports_user_control():
    rig = Rig()
    rig.ctl.abort_on = "move"
    result = rig.call("move", x=10, y=10)
    assert result["is_error"] and "took control" in text(result)
    assert ("release_all",) in rig.ctl.calls


def test_tool_calls_never_overlap_and_keep_their_order():
    # Claude may send several actions in one turn. Whatever the host does with
    # them, two must never drive the mouse at the same moment.
    import asyncio
    import time

    rig = Rig()
    active = {"now": 0, "most": 0}
    plain_click = rig.ctl.click

    def slow_click(*args, **kwargs):
        active["now"] += 1
        active["most"] = max(active["most"], active["now"])
        time.sleep(0.03)
        active["now"] -= 1
        return plain_click(*args, **kwargs)

    rig.ctl.click = slow_click

    async def go():
        await rig.runner.call("screenshot", {})
        return await asyncio.gather(
            rig.runner.call("click", {"x": 10, "y": 10, "observe": False}),
            rig.runner.call("click", {"x": 20, "y": 20, "observe": False}),
            rig.runner.call("click", {"x": 30, "y": 30, "observe": False}),
        )

    results = run(go())
    assert all(not r["is_error"] for r in results)
    assert active["most"] == 1
    assert [c[1:3] for c in rig.ctl.calls if c[0] == "click"] == [(15.0, 15.0), (30.0, 30.0), (45.0, 45.0)]


def test_no_action_runs_before_the_first_screenshot():
    rig = Rig()
    rig.gate.mark_stale()  # where every session and every new instruction starts
    for tool, args in (("click", {"x": 10, "y": 10}), ("type_text", {"text": "hi"}),
                       ("key", {"keys": "return"}), ("open_app", {"name": "Safari"})):
        result = rig.call(tool, **args)
        assert result["is_error"] and "new screenshot" in text(result), tool
    assert rig.ctl.calls == [] and rig.opened == []
    assert not rig.call("screenshot")["is_error"]
    assert not rig.call("click", x=10, y=10)["is_error"]


def test_an_action_cut_short_says_part_of_it_may_have_happened():
    rig = Rig()
    rig.ctl.abort_on = "type_text"
    result = rig.call("type_text", text="a long paragraph")
    said = text(result)
    assert result["is_error"] and "Not executed" not in said
    assert "part of it may" in said and "new screenshot" in said


def test_a_motion_in_flight_stops_while_the_user_is_in_control():
    rig = Rig()
    assert not rig.ctl.should_abort()
    rig.gate.hold("bar")
    rig.gate.mark_fresh()  # even if something has marked the view fresh meanwhile
    assert rig.ctl.should_abort()
    rig.gate.release("bar")
    assert not rig.ctl.should_abort()


def test_a_cancelled_call_stops_its_worker_before_it_returns():
    # A steer or a lost connection cancels the call. The thread doing the typing
    # must stop too, and the next call must not start while it is still going.
    typer = SlowTyper()
    rig = Rig(ctl=typer)

    async def go():
        task = asyncio.create_task(rig.runner.call("type_text", {"text": "x" * 3000}))
        while typer.typed < 20 and not task.done():
            await asyncio.sleep(0.001)
        assert not task.done(), "the typing never started"
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        at_return, running = typer.typed, typer.running
        await asyncio.sleep(0.05)
        return at_return, running, typer.typed

    at_return, running, later = run(go())
    assert not running and later == at_return < 3000
    assert typer.calls[-1] == ("release_all",)
    assert not rig.gate.killed and not rig.gate.stale  # stopped by the cancellation alone


def test_a_screenshot_that_fails_after_an_action_does_not_make_the_action_look_failed():
    # Told "click failed", Claude may click again. The click happened: say so.
    rig = Rig()

    def broken():
        raise RuntimeError("the display went to sleep")

    rig.screen.capture = broken
    result = rig.call("click", x=100, y=100)
    said = text(result)
    assert not result["is_error"] and said.startswith("Clicked")
    assert "screenshot afterwards failed" in said and "display went to sleep" in said
    assert [call[0] for call in rig.ctl.calls] == ["click"]
    assert rig.gate.stale  # the next action needs a real look first


def test_nothing_clicks_or_types_while_a_password_field_has_the_keyboard():
    # macOS hides the keyboard from Spelunking then, so Esc twice could not be seen.
    rig = Rig()
    rig.ctl.block = "A password field has the keyboard."
    for tool, args in (("click", {"x": 10, "y": 10}), ("move", {"x": 10, "y": 10}),
                       ("drag", {"x0": 1, "y0": 1, "x1": 9, "y1": 9}),
                       ("scroll", {"x": 10, "y": 10, "direction": "down"}),
                       ("type_text", {"text": "hunter2"}), ("key", {"keys": "return"})):
        result = rig.call(tool, **args)
        assert result["is_error"] and "password field" in text(result), tool
    assert rig.ctl.calls == []
    assert not rig.call("screenshot")["is_error"]  # looking is still allowed
    rig.ctl.block = ""
    assert not rig.call("click", x=10, y=10)["is_error"]


def test_opening_an_app_is_still_allowed_then_so_claude_can_move_away():
    # A terminal with Secure Keyboard Entry switched on has the same effect as a
    # password field for as long as it is in front. Opening another app ends that,
    # and it presses no key and clicks nothing.
    rig = Rig()
    rig.ctl.block = "A password field has the keyboard."
    assert not rig.call("open_app", name="Safari", observe=False)["is_error"]
    assert not rig.call("open_url", url="https://example.com", observe=False)["is_error"]
    assert rig.opened == [("app", "Safari"), ("url", "https://example.com")]


def test_typing_stops_when_a_password_field_takes_the_keyboard_midway():
    typer = SlowTyper()
    rig = Rig(ctl=typer)

    async def go():
        task = asyncio.create_task(rig.runner.call("type_text", {"text": "x" * 3000}))
        while typer.typed < 20 and not task.done():
            await asyncio.sleep(0.001)
        typer.block = "A password field has the keyboard."
        return await task

    result = run(go())
    assert result["is_error"] and "password field" in text(result)
    assert typer.typed < 3000


def test_the_log_names_tools_and_numbers_but_never_what_was_written():
    rig = Rig()
    rig.call("key", keys="h")
    rig.call("key", keys="hunter2")  # not a key at all, but it must not be kept either
    rig.call("key", keys="cmd+s")
    rig.call("type_text", text="hunter2 secret")
    rig.call("confirm", summary="Send the offer letter to dana@example.com?")
    rig.call("open_url", url="https://bank.example.com/login?token=abc123")
    rig.call("annotate", shape="label", x=10, y=10, label="Private note")
    rig.call("click", x=100, y=200, button="right")
    rig.call("open_app", name="Safari")
    log = "\n".join(rig.log)
    for kept_out in ("hunter2", "dana@example.com", "offer letter", "abc123", "token", "Private note", "/login"):
        assert kept_out not in log, kept_out
    assert not any(line.startswith("key ") and "keys=h" in line for line in rig.log)
    for kept in ("keys=cmd+s", "url=bank.example.com", "button=right", "x=100", "y=200", "name=Safari",
                 "type_text", "confirm", "annotate"):
        assert kept in log, kept


def test_type_text_says_what_a_newline_does_where_return_sends():
    spec = {s.name: s for s in TOOL_SPECS}["type_text"]
    assert "sends" in spec.description and "shift+return" in spec.description


# -- the view that goes out with an instruction --------------------------------


def test_instruction_view_returns_one_api_image_block_and_makes_the_view_fresh():
    rig = Rig()
    rig.gate.mark_stale()
    (block,) = run(rig.runner.instruction_view())
    assert block["type"] == "image" and block["source"]["type"] == "base64"
    assert block["source"]["media_type"] == "image/jpeg"
    assert Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))).size == (1280, 720)
    assert not rig.gate.stale and rig.screen.captures == 1


def test_instruction_view_is_empty_and_takes_no_picture_while_paused_or_stopped():
    rig = Rig()
    rig.gate.hold("bar")
    assert run(rig.runner.instruction_view()) == [] and rig.screen.captures == 0
    rig.gate.release("bar")
    rig.gate.kill()
    assert run(rig.runner.instruction_view()) == [] and rig.screen.captures == 0


def test_instruction_view_is_empty_when_the_user_moved_during_the_capture():
    rig = Rig()
    real = rig.screen.capture
    rig.screen.capture = lambda: (rig.gate.mark_stale(), real())[1]
    assert run(rig.runner.instruction_view()) == [] and rig.gate.stale


def test_instruction_view_is_empty_when_the_task_was_stopped_during_the_capture():
    rig = Rig()
    real = rig.screen.capture
    rig.screen.capture = lambda: (rig.gate.kill(), real())[1]
    assert run(rig.runner.instruction_view()) == []
    assert rig.log == [], "nothing went out, so nothing says a view was sent"


def test_instruction_view_is_empty_when_the_capture_fails():
    rig = Rig()

    def broken():
        raise OSError("no display")

    rig.screen.capture = broken
    assert run(rig.runner.instruction_view()) == []
    assert any("view for the instruction failed: OSError" in line for line in rig.log)


def test_instruction_view_logs_that_a_view_went_out_and_nothing_about_the_screen():
    rig = Rig()
    run(rig.runner.instruction_view())
    assert rig.log == ["view sent with the instruction"]


# -- after a no -----------------------------------------------------------------


def test_a_plain_no_stops_every_action_that_follows_but_not_looking():
    rig = Rig(answers=[(False, "")])
    assert "exactly as it is" in text(rig.call("confirm", summary="Send the email to Dana"))
    for tool, args in (("key", {"keys": "cmd+w"}), ("click", {"x": 10, "y": 10}),
                       ("type_text", {"text": "x"}), ("open_app", {"name": "Mail"})):
        result = rig.call(tool, **args)
        assert result["is_error"] and "said no" in text(result), tool
    assert rig.ctl.calls == [] and rig.opened == []
    assert not rig.call("screenshot")["is_error"]


def test_after_a_plain_no_every_tool_that_changes_the_mac_is_refused():
    rig = Rig(answers=[(False, "")])
    rig.call("confirm", summary="Send the email to Dana")
    for tool, args in (("move", {"x": 10, "y": 10}), ("drag", {"x0": 10, "y0": 10, "x1": 50, "y1": 50}),
                       ("scroll", {"x": 10, "y": 10, "direction": "down"}),
                       ("open_url", {"url": "https://example.com"})):
        result = rig.call(tool, **args)
        assert result["is_error"] and "said no" in text(result), tool
    assert rig.ctl.calls == [] and rig.opened == []


def test_a_no_that_comes_with_a_new_instruction_does_not_block():
    rig = Rig(answers=[(False, 'The user said instead: "send it to Bob"')])
    reply = text(rig.call("confirm", summary="Send the email to Dana"))
    assert "Bob" in reply and not rig.gate.denied
    # Nothing in code stops Claude here, so the reply itself says what not to do.
    assert "do not close, discard or undo anything unless" in reply


def test_an_approval_after_a_no_lifts_the_block():
    rig = Rig(answers=[(False, ""), (True, "")])
    rig.call("confirm", summary="Send it")
    rig.call("confirm", summary="Save it as a draft")
    assert not rig.gate.denied and not rig.call("click", x=10, y=10)["is_error"]

