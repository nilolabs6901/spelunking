"""Mac backends. Runs only on macOS.

Nothing here posts an input event, captures the screen, creates an event tap
or asks macOS for a permission: the guard fixture below turns any of those
into a test failure.
"""

import io
import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS only", allow_module_level=True)

import Quartz  # noqa: E402

from spelunking.arbiter import InputArbiter, RawEvent  # noqa: E402
from spelunking.config import Config  # noqa: E402
from spelunking.control import Aborted  # noqa: E402
from spelunking.keys import parse_combo  # noqa: E402
from spelunking.screen import fit_size  # noqa: E402

FORBIDDEN = (
    "CGEventPost",
    "CGEventTapCreate",
    "CGWindowListCreateImage",
    "CGRequestPostEventAccess",
    "CGRequestListenEventAccess",
    "CGRequestScreenCaptureAccess",
)


@pytest.fixture(autouse=True)
def no_side_effects(monkeypatch):
    def forbid(name):
        def stop(*args, **kwargs):
            raise AssertionError(f"a test reached Quartz.{name}")
        return stop

    for name in FORBIDDEN:
        monkeypatch.setattr(Quartz, name, forbid(name))


MODS = (
    Quartz.kCGEventFlagMaskCommand
    | Quartz.kCGEventFlagMaskShift
    | Quartz.kCGEventFlagMaskAlternate
    | Quartz.kCGEventFlagMaskControl
)


def tag(ev):
    return Quartz.CGEventGetIntegerValueField(ev, Quartz.kCGEventSourceUserData)


def keycode(ev):
    return Quartz.CGEventGetIntegerValueField(ev, Quartz.kCGKeyboardEventKeycode)


def kind(ev):
    return Quartz.CGEventGetType(ev)


def where(ev):
    p = Quartz.CGEventGetLocation(ev)
    return (p.x, p.y)


def text_of(ev):
    return Quartz.CGEventKeyboardGetUnicodeString(ev, 64, None, None)[1]


def controller(**kw):
    from spelunking.mac.input import QuartzController

    posted = []
    c = QuartzController(post=posted.append, sleep=lambda s: None, **kw)
    c.speed = "instant"
    return c, posted


# -- input: building events ---------------------------------------------------


def test_quartz_imports_and_event_fields_exist():
    for name in ("kCGEventSourceUserData", "kCGHIDEventTap", "CGEventCreateMouseEvent",
                 "CGEventKeyboardSetUnicodeString", "CGEventCreateScrollWheelEvent"):
        assert hasattr(Quartz, name), name


def test_flags_for_modifiers():
    from spelunking.mac.input import flags_for

    assert flags_for(frozenset({"cmd", "shift"})) == (
        Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskShift
    )
    assert flags_for(frozenset({"alt"})) == Quartz.kCGEventFlagMaskAlternate
    assert flags_for(frozenset({"ctrl"})) == Quartz.kCGEventFlagMaskControl
    assert flags_for(frozenset({"fn"})) == Quartz.kCGEventFlagMaskSecondaryFn
    assert flags_for(frozenset()) == 0


def test_built_events_carry_the_magic_tag():
    from spelunking.mac.input import MAGIC, build_key_events

    events = build_key_events(parse_combo("cmd+s"))
    assert MAGIC == 0x5350454C
    assert [tag(e) for e in events] == [MAGIC] * 4
    assert [keycode(e) for e in events] == [55, 1, 1, 55]
    assert [kind(e) for e in events] == [
        Quartz.kCGEventFlagsChanged, Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp, Quartz.kCGEventFlagsChanged,
    ]
    assert [Quartz.CGEventGetFlags(e) & MODS for e in events] == [
        Quartz.kCGEventFlagMaskCommand, Quartz.kCGEventFlagMaskCommand, Quartz.kCGEventFlagMaskCommand, 0,
    ]


def test_modifiers_release_in_reverse_order():
    from spelunking.mac.input import build_key_events

    events = build_key_events(parse_combo("ctrl+shift+cmd+4"))
    codes = [keycode(e) for e in events]
    assert codes[3:5] == [21, 21]
    assert codes[:3] == list(reversed(codes[5:]))
    assert Quartz.CGEventGetFlags(events[3]) & MODS == (
        Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskShift | Quartz.kCGEventFlagMaskCommand
    )
    assert Quartz.CGEventGetFlags(events[-1]) & MODS == 0


def test_plain_key_has_no_modifier_flags_and_keeps_arrow_flags():
    from spelunking.mac.input import build_key_events

    down, up = build_key_events(parse_combo("left"))
    assert (keycode(down), keycode(up)) == (123, 123)
    assert Quartz.CGEventGetFlags(down) & MODS == 0
    # Arrow keys carry these on a real keyboard. Stripping them changes what apps see.
    assert Quartz.CGEventGetFlags(down) & Quartz.kCGEventFlagMaskNumericPad


def test_text_events_carry_the_text_without_modifiers():
    from spelunking.mac.input import MAGIC, build_text_events

    down, up = build_text_events("héllo \U0001F600")
    assert text_of(down) == text_of(up) == "héllo \U0001F600"
    assert (kind(down), kind(up)) == (Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp)
    assert tag(down) == tag(up) == MAGIC
    assert Quartz.CGEventGetFlags(down) & MODS == 0


def test_click_events_set_button_click_state_and_flags():
    from spelunking.mac.input import MAGIC, build_click_events

    events = build_click_events(400.0, 300.0, "left", 2, frozenset({"cmd"}))
    assert [kind(e) for e in events] == [Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp] * 2
    assert [Quartz.CGEventGetIntegerValueField(e, Quartz.kCGMouseEventClickState) for e in events] == [1, 1, 2, 2]
    assert all(where(e) == (400.0, 300.0) for e in events)
    assert all(tag(e) == MAGIC for e in events)
    assert all(Quartz.CGEventGetFlags(e) & MODS == Quartz.kCGEventFlagMaskCommand for e in events)


def test_right_and_middle_clicks_use_their_own_event_types():
    from spelunking.mac.input import build_click_events

    right = build_click_events(10.0, 10.0, "right", 1, frozenset())
    assert [kind(e) for e in right] == [Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp]
    middle = build_click_events(10.0, 10.0, "middle", 1, frozenset())
    assert [kind(e) for e in middle] == [Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp]
    assert Quartz.CGEventGetIntegerValueField(middle[0], Quartz.kCGMouseEventButtonNumber) == 2
    assert Quartz.CGEventGetFlags(right[0]) & MODS == 0


def test_scroll_event_is_in_lines_with_quartz_signs():
    from spelunking.mac.input import LINES_PER_CLICK, MAGIC, build_scroll_event

    down = build_scroll_event(0, -3)
    assert kind(down) == Quartz.kCGEventScrollWheel and tag(down) == MAGIC
    assert Quartz.CGEventGetIntegerValueField(down, Quartz.kCGScrollWheelEventDeltaAxis1) == -3 * LINES_PER_CLICK
    assert Quartz.CGEventGetIntegerValueField(down, Quartz.kCGScrollWheelEventDeltaAxis2) == 0
    # The controller's dx is positive to the right. Quartz axis 2 is positive to the left.
    right = build_scroll_event(2, 0)
    assert Quartz.CGEventGetIntegerValueField(right, Quartz.kCGScrollWheelEventDeltaAxis2) == -2 * LINES_PER_CLICK
    assert Quartz.CGEventGetFlags(right) & MODS == 0


# -- input: the controller ----------------------------------------------------


def test_position_returns_point_inside_display():
    from spelunking.mac.input import QuartzController

    x, y = QuartzController().position()
    bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    assert 0 <= x <= bounds.size.width and 0 <= y <= bounds.size.height


def test_move_ends_exactly_on_the_target():
    c, posted = controller()
    c.move(300.0, 200.0, "normal")
    assert posted and all(kind(e) == Quartz.kCGEventMouseMoved for e in posted)
    assert where(posted[-1]) == (300.0, 200.0)


def test_instant_move_is_a_single_event():
    c, posted = controller()
    c.move(300.0, 200.0, "instant")
    assert len(posted) == 1 and where(posted[0]) == (300.0, 200.0)


def test_move_stops_when_the_user_takes_over():
    c, posted = controller()
    c.should_abort = lambda: True
    with pytest.raises(Aborted):
        c.move(300.0, 200.0, "normal")
    assert posted == []


def test_click_moves_then_presses_and_releases():
    c, posted = controller()
    c.click(400.0, 300.0)
    assert [kind(e) for e in posted] == [
        Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp,
    ]
    assert all(where(e) == (400.0, 300.0) for e in posted)


def test_click_is_not_started_once_the_user_has_taken_over():
    c, posted = controller()
    c.should_abort = lambda: True
    with pytest.raises(Aborted):
        c.click(400.0, 300.0)
    assert Quartz.kCGEventLeftMouseDown not in [kind(e) for e in posted]


def test_triple_click_counts_up():
    c, posted = controller()
    c.click(400.0, 300.0, "left", 3)
    states = [Quartz.CGEventGetIntegerValueField(e, Quartz.kCGMouseEventClickState) for e in posted[1:]]
    assert states == [1, 1, 2, 2, 3, 3]


def test_drag_holds_the_button_from_start_to_end():
    c, posted = controller()
    c.drag(100.0, 100.0, 300.0, 200.0, "fast")
    kinds = [kind(e) for e in posted]
    down = kinds.index(Quartz.kCGEventLeftMouseDown)
    assert where(posted[down]) == (100.0, 100.0)
    assert set(kinds[:down]) == {Quartz.kCGEventMouseMoved}
    assert kinds[-1] == Quartz.kCGEventLeftMouseUp and where(posted[-1]) == (300.0, 200.0)
    assert kinds[down + 1:-1] and set(kinds[down + 1:-1]) == {Quartz.kCGEventLeftMouseDragged}
    assert where(posted[-2]) == (300.0, 200.0)


def test_drag_is_never_instant():
    # A drag that jumps straight to the end is ignored by most apps.
    c, posted = controller()
    c.drag(100.0, 100.0, 900.0, 600.0, "instant")
    assert [kind(e) for e in posted].count(Quartz.kCGEventLeftMouseDragged) >= 5


def test_interrupted_drag_lets_go_of_the_button():
    c, posted = controller()
    c.should_abort = lambda: any(kind(e) == Quartz.kCGEventLeftMouseDown for e in posted)
    with pytest.raises(Aborted):
        c.drag(100.0, 100.0, 300.0, 200.0, "fast")
    assert kind(posted[-1]) == Quartz.kCGEventLeftMouseUp


def test_release_all_from_another_caller_lifts_the_button_once():
    c, posted = controller()
    state = {"stop": False}

    def post(ev):
        posted.append(ev)
        if kind(ev) == Quartz.kCGEventLeftMouseDragged and not state["stop"]:
            state["stop"] = True
            c.release_all()  # what Session.stop does while a drag is under way

    c._post = post
    c.should_abort = lambda: state["stop"]
    with pytest.raises(Aborted):
        c.drag(100.0, 100.0, 300.0, 200.0, "fast")
    assert [kind(e) for e in posted].count(Quartz.kCGEventLeftMouseUp) == 1


def test_release_all_does_nothing_when_nothing_is_held():
    c, posted = controller()
    c.release_all()
    assert posted == []


def test_scroll_moves_to_the_point_first():
    c, posted = controller()
    c.scroll(500.0, 400.0, 0, -3)
    assert [kind(e) for e in posted] == [Quartz.kCGEventMouseMoved, Quartz.kCGEventScrollWheel]
    assert where(posted[0]) == (500.0, 400.0)


def test_a_long_scroll_is_sent_as_several_small_ones():
    from spelunking.mac.input import LINES_PER_CLICK

    c, posted = controller()
    c.scroll(500.0, 400.0, 0, -30)
    lines = [Quartz.CGEventGetIntegerValueField(e, Quartz.kCGScrollWheelEventDeltaAxis1) for e in posted[1:]]
    assert sum(lines) == -30 * LINES_PER_CLICK
    assert len(lines) > 1 and all(-5 * LINES_PER_CLICK <= n < 0 for n in lines)


def test_type_text_sends_text_chunks_and_real_return_and_tab():
    c, posted = controller()
    c.type_text("hi\tthere\n")
    seen = [("key", keycode(e)) if keycode(e) in (36, 48) else ("text", text_of(e)) for e in posted]
    assert seen == [
        ("text", "hi"), ("text", "hi"), ("key", 48), ("key", 48),
        ("text", "there"), ("text", "there"), ("key", 36), ("key", 36),
    ]
    assert all(Quartz.CGEventGetFlags(e) & MODS == 0 for e in posted)


def test_long_text_is_sent_in_chunks_of_twenty_units():
    c, posted = controller()
    c.type_text("x" * 45)
    assert [len(text_of(e)) for e in posted[::2]] == [20, 20, 5]


def test_typing_stops_when_the_user_takes_over():
    c, posted = controller()
    c.should_abort = lambda: len(posted) >= 2
    with pytest.raises(Aborted):
        c.type_text("x" * 45)
    assert len(posted) == 2


def test_key_repeat_presses_each_time():
    c, posted = controller()
    c.key(parse_combo("down"), 3)
    assert [(kind(e), keycode(e)) for e in posted] == [
        (Quartz.kCGEventKeyDown, 125), (Quartz.kCGEventKeyUp, 125),
    ] * 3


def test_key_lets_go_of_modifiers_when_posting_fails():
    c, posted = controller()

    def post(ev):
        posted.append(ev)
        if kind(ev) == Quartz.kCGEventKeyDown:
            raise RuntimeError("post failed")

    c._post = post
    with pytest.raises(RuntimeError):
        c.key(parse_combo("cmd+s"))
    last = posted[-1]
    assert (kind(last), keycode(last)) == (Quartz.kCGEventFlagsChanged, 55)
    assert Quartz.CGEventGetFlags(last) & MODS == 0


# -- permissions --------------------------------------------------------------


def test_permission_checks_return_bools():
    from spelunking.mac import perms

    assert isinstance(perms.accessibility_trusted(), bool)
    assert isinstance(perms.input_monitoring_allowed(), bool)
    assert isinstance(perms.screen_capture_allowed(), bool)


def test_missing_permissions_are_listed_by_name(monkeypatch):
    from spelunking.mac import perms

    monkeypatch.setattr(perms, "accessibility_trusted", lambda: False)
    monkeypatch.setattr(perms, "screen_capture_allowed", lambda: False)
    # Watching input comes with Accessibility, so it is never asked for as a third thing.
    assert perms.missing() == ["Accessibility", "Screen Recording"]
    monkeypatch.setattr(perms, "screen_capture_allowed", lambda: True)
    assert perms.missing() == ["Accessibility"]
    monkeypatch.setattr(perms, "accessibility_trusted", lambda: True)
    assert perms.missing() == []


def test_request_asks_only_for_what_is_named(monkeypatch):
    from spelunking.mac import perms

    asked = []
    monkeypatch.setattr(perms, "request_accessibility", lambda: asked.append("a"))
    monkeypatch.setattr(perms, "request_screen_capture", lambda: asked.append("s"))
    monkeypatch.setattr(perms, "request_input_monitoring", lambda: asked.append("i"))
    perms.request(["Screen Recording"])
    perms.request(["Accessibility", "Input Monitoring"])
    assert asked == ["s", "a", "i"]


def test_permission_requests_use_the_system_prompts(monkeypatch):
    from spelunking.mac import perms

    asked = []
    for name in ("CGRequestPostEventAccess", "CGRequestListenEventAccess", "CGRequestScreenCaptureAccess"):
        monkeypatch.setattr(Quartz, name, lambda name=name: asked.append(name) or False)
    perms.request_accessibility()
    perms.request_input_monitoring()
    perms.request_screen_capture()
    assert asked == ["CGRequestPostEventAccess", "CGRequestListenEventAccess", "CGRequestScreenCaptureAccess"]


# -- event tap ----------------------------------------------------------------


def test_tap_maps_keys_with_modifiers():
    from spelunking.mac.tap import raw_event

    flags = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate | 0x100
    ev = raw_event(Quartz.kCGEventKeyDown, 49, flags, 0, 0, 0, 0, 5.0)
    assert ev == RawEvent("key_down", False, 5.0, key="space", mods=frozenset({"ctrl", "alt"}))
    assert raw_event(Quartz.kCGEventKeyDown, 53, 0x100, 0, 0, 0, 0, 1.0).key == "escape"


def test_tap_marks_spelunkings_own_events_and_held_keys():
    from spelunking.mac.input import MAGIC
    from spelunking.mac.tap import raw_event

    assert raw_event(Quartz.kCGEventKeyDown, 0, 0, MAGIC, 0, 0, 0, 1.0).synthetic is True
    assert raw_event(Quartz.kCGEventKeyDown, 0, 0, 0, 0, 0, 0, 1.0).synthetic is False
    assert raw_event(Quartz.kCGEventKeyDown, 125, 0, 0, 1, 0, 0, 1.0).repeat is True


def test_tap_treats_arrow_key_fn_flag_as_no_modifier():
    from spelunking.mac.tap import raw_event

    flags = Quartz.kCGEventFlagMaskSecondaryFn | Quartz.kCGEventFlagMaskNumericPad
    assert raw_event(Quartz.kCGEventKeyDown, 123, flags, 0, 0, 0, 0, 1.0).mods == frozenset()


def test_tap_maps_mouse_and_scroll():
    from spelunking.mac.tap import raw_event

    assert raw_event(Quartz.kCGEventMouseMoved, 0, 0, 0, 0, 3, -4, 1.0) == RawEvent(
        "mouse_move", False, 1.0, dx=3.0, dy=-4.0)
    assert raw_event(Quartz.kCGEventLeftMouseDragged, 0, 0, 0, 0, 1, 1, 1.0).kind == "mouse_move"
    for t in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown):
        assert raw_event(t, 0, 0, 0, 0, 0, 0, 1.0).kind == "mouse_down"
    assert raw_event(Quartz.kCGEventScrollWheel, 0, 0, 0, 0, 0, 0, 1.0).kind == "scroll"


def test_tap_ignores_event_types_it_does_not_use():
    from spelunking.mac.tap import raw_event

    assert raw_event(Quartz.kCGEventKeyUp, 0, 0, 0, 0, 0, 0, 1.0) is None
    assert raw_event(Quartz.kCGEventFlagsChanged, 55, 0, 0, 0, 0, 0, 1.0) is None


def test_unknown_keycode_still_counts_as_a_key():
    from spelunking.mac.tap import raw_event

    ev = raw_event(Quartz.kCGEventKeyDown, 250, 0, 0, 0, 0, 0, 1.0)
    assert ev.kind == "key_down" and ev.key is None


def test_event_mask_listens_for_keys_modifiers_mouse_and_scroll_only():
    from spelunking.mac.tap import EVENT_MASK

    def bit(t):
        return bool(EVENT_MASK & Quartz.CGEventMaskBit(t))

    assert all(bit(t) for t in (
        Quartz.kCGEventKeyDown, Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown,
        Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventLeftMouseDragged,
        Quartz.kCGEventScrollWheel,
    ))
    # Modifiers alone are heard only so that one can be held to talk. Key-up still is not.
    assert bit(Quartz.kCGEventFlagsChanged)
    assert not bit(Quartz.kCGEventKeyUp)


def test_tap_does_not_start_or_prompt_without_permission(monkeypatch):
    from spelunking.mac import perms
    from spelunking.mac.tap import EventTap

    monkeypatch.setattr(perms, "input_monitoring_allowed", lambda: False)
    arbiter = InputArbiter(parse_combo("ctrl+alt+space"), on_user_activity=lambda: None,
                           on_kill=lambda: None, on_hotkey=lambda: None)
    tap = EventTap(arbiter)
    assert tap.available is False
    assert tap.start() is False  # the guard fixture fails the test if a tap is created
    assert tap.available is False
    tap.stop()


# -- capture ------------------------------------------------------------------


def quadrants(w, h):
    """A w x h image: red top left, green top right, blue bottom left, white bottom right."""
    cs = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, cs, Quartz.kCGImageAlphaPremultipliedLast)

    def fill(r, g, b, x, y):
        Quartz.CGContextSetRGBFillColor(ctx, r, g, b, 1)
        Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(x, y, w / 2, h / 2))

    # Core Graphics counts y from the bottom, so the top half starts at h / 2.
    fill(1, 0, 0, 0, h / 2)
    fill(0, 1, 0, w / 2, h / 2)
    fill(0, 0, 1, 0, 0)
    fill(1, 1, 1, w / 2, 0)
    return Quartz.CGBitmapContextCreateImage(ctx)


def near(pixel, want):
    return all(abs(a - b) <= 40 for a, b in zip(pixel, want))


def assert_quadrants(image):
    w, h = image.size
    assert near(image.getpixel((w // 4, h // 4)), (255, 0, 0))
    assert near(image.getpixel((3 * w // 4, h // 4)), (0, 255, 0))
    assert near(image.getpixel((w // 4, 3 * h // 4)), (0, 0, 255))
    assert near(image.getpixel((3 * w // 4, 3 * h // 4)), (255, 255, 255))


def decode(shot):
    from PIL import Image

    return Image.open(io.BytesIO(shot.data)).convert("RGB")


@pytest.fixture
def fake_capture(monkeypatch):
    """Stand in for the real capture call. Records what was asked for."""
    from spelunking.mac import perms

    calls = []

    def create(rect, option, window, image_option):
        calls.append((rect, option, window, image_option))
        return quadrants(max(2, int(rect.size.width)), max(2, int(rect.size.height)))

    monkeypatch.setattr(perms, "screen_capture_allowed", lambda: True)
    monkeypatch.setattr(Quartz, "CGWindowListCreateImage", create)
    return calls


def test_display_geometry_matches_main_display():
    from spelunking.mac.capture import display_geometry

    geo = display_geometry(1280, 1_000_000)
    bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    assert (geo.logical_w, geo.logical_h) == (int(bounds.size.width), int(bounds.size.height))
    assert geo.pixel_w >= geo.logical_w and geo.pixel_h >= geo.logical_h
    assert geo.model_w <= 1280 and geo.model_w * geo.model_h <= 1_000_000
    if (geo.logical_w, geo.logical_h) == (1920, 1080):
        assert (geo.model_w, geo.model_h) == (1280, 720)


def test_image_conversion_keeps_orientation_and_scales():
    from spelunking.mac.capture import image_to_pil

    image = image_to_pil(quadrants(400, 200), (200, 100))
    assert image.size == (200, 100) and image.mode == "RGB"
    assert_quadrants(image)


def test_pick_relative_window_is_the_backmost_of_ours_on_screen():
    from spelunking.mac.capture import pick_relative_window

    assert pick_relative_window([5, 9, 7, 3], [9, 3]) == 3
    assert pick_relative_window([5, 9, 7, 3], [9]) == 9
    assert pick_relative_window([5, 7], [9]) is None
    assert pick_relative_window([5, 7], []) is None


def test_capture_returns_a_screenshot_at_model_size(fake_capture):
    from spelunking.mac.capture import QuartzScreen

    screen = QuartzScreen(Config())
    geo = screen.geometry()
    shot = screen.capture()
    assert (shot.width, shot.height, shot.mime) == (geo.model_w, geo.model_h, "image/jpeg")
    image = decode(shot)
    assert image.size == (geo.model_w, geo.model_h)
    assert_quadrants(image)
    rect, option, window, _ = fake_capture[0]
    assert (rect.origin.x, rect.origin.y, rect.size.width, rect.size.height) == (0, 0, geo.logical_w, geo.logical_h)
    assert option == Quartz.kCGWindowListOptionOnScreenOnly and window == Quartz.kCGNullWindowID


def test_capture_leaves_out_spelunkings_own_windows(fake_capture, monkeypatch):
    from spelunking.mac import capture

    monkeypatch.setattr(capture, "onscreen_window_ids", lambda: [5, 9, 7, 3])
    capture.QuartzScreen(Config(), exclude_window_ids=lambda: [9, 7]).capture()
    _, option, window, _ = fake_capture[0]
    assert option == Quartz.kCGWindowListOptionOnScreenBelowWindow and window == 7


def test_capture_region_zooms_a_pixel_box(fake_capture):
    from spelunking.mac.capture import QuartzScreen

    screen = QuartzScreen(Config())
    geo = screen.geometry()
    shot = screen.capture_region((0, 0, 400, 200))
    assert (shot.width, shot.height) == fit_size(400, 200, geo.model_w, geo.model_h)
    rect = fake_capture[0][0]
    scale = geo.pixel_w / geo.logical_w
    assert (rect.size.width, rect.size.height) == (400 / scale, 200 / scale)
    assert_quadrants(decode(shot))


def test_png_setting_is_honored(fake_capture):
    from spelunking.mac.capture import QuartzScreen

    assert QuartzScreen(Config(screenshot_format="png")).capture().mime == "image/png"


def test_capture_refuses_clearly_without_screen_recording(monkeypatch):
    from spelunking.mac import perms
    from spelunking.mac.capture import QuartzScreen

    monkeypatch.setattr(perms, "screen_capture_allowed", lambda: False)
    with pytest.raises(RuntimeError, match="Screen Recording"):
        QuartzScreen(Config()).capture()  # the guard fixture fails the test if a capture is attempted


# -- windows ------------------------------------------------------------------


def test_frontmost_app_is_a_pid_and_a_name():
    from spelunking.mac.windows import frontmost_app

    front = frontmost_app()
    assert front is None or (isinstance(front[0], int) and isinstance(front[1], str) and front[1])


def test_window_helpers_fail_soft_on_something_that_is_not_a_window():
    from spelunking.mac import windows

    assert windows.style_overlay(object()) is False
    assert windows.style_bar(object()) is False
    assert windows.window_number(object()) == 0
    assert windows.set_click_through(object(), True) is False
    assert windows.activate(-1) is False


# -- diagnostics --------------------------------------------------------------


def mac_checks(monkeypatch, accessibility, screen, listen):
    from spelunking import check
    from spelunking.mac import perms
    from spelunking.policy import OpenPolicy

    monkeypatch.setattr(check, "find_claude", lambda configured: "/usr/local/bin/claude")
    # The sign-in is not what these tests are about. A stand-in answers for
    # Claude Code, so the real one is never started, and the environment is
    # an empty one, so a key in this shell changes nothing.
    policy = OpenPolicy(auth_check=lambda path: {"loggedIn": True, "authMethod": "claude.ai"})
    monkeypatch.setattr(perms, "accessibility_trusted", lambda: accessibility)
    monkeypatch.setattr(perms, "screen_capture_allowed", lambda: screen)
    monkeypatch.setattr(perms, "input_monitoring_allowed", lambda: listen or accessibility)
    results = check.run_checks(Config(), platform="darwin", policy=policy, environ={})
    return {r.name: r for r in results}, check.exit_code(results)


def test_check_counts_two_permissions_to_grant_not_three(monkeypatch):
    results, code = mac_checks(monkeypatch, accessibility=False, screen=False, listen=False)
    assert code == 1
    assert not results["Accessibility"].ok and not results["Screen Recording"].ok
    watching = results["Watching input"]
    assert watching.ok and watching.warn and "Accessibility" in watching.detail
    assert sum(1 for r in results.values() if not r.ok) == 2


def test_check_passes_with_both_permissions(monkeypatch):
    results, code = mac_checks(monkeypatch, accessibility=True, screen=True, listen=False)
    assert code == 0 and results["Watching input"].ok and not results["Watching input"].warn
    assert "1920x1080" in results["Display"].detail or "x" in results["Display"].detail


# -- window styling on a real, never shown, AppKit window ----------------------


class WidgetStandIn:
    """Looks like a Qt widget to mac.windows: winId() is the address of an NSView."""

    def __init__(self):
        import AppKit
        import objc

        AppKit.NSApplication.sharedApplication()
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, 200, 60), 0, AppKit.NSBackingStoreBuffered, True)
        self._address = objc.pyobjc_id(self.window.contentView())

    def winId(self):
        return self._address


def test_overlay_styling_reaches_the_real_window():
    import AppKit

    from spelunking.mac import windows

    stand_in = WidgetStandIn()
    assert windows.style_overlay(stand_in) is True
    window = stand_in.window
    assert window.level() == windows.OVERLAY_LEVEL
    assert window.ignoresMouseEvents() and not window.isOpaque() and not window.hidesOnDeactivate()
    behavior = window.collectionBehavior()
    assert behavior & AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
    assert behavior & AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
    assert not window.isVisible()  # styling never shows it


def test_orb_styling_puts_it_between_the_overlay_and_the_bar():
    from spelunking.mac import windows

    stand_in = WidgetStandIn()
    assert windows.style_orb(stand_in) is True
    window = stand_in.window
    assert window.level() == windows.ORB_LEVEL == windows.OVERLAY_LEVEL + 1
    assert not window.ignoresMouseEvents() and not window.hidesOnDeactivate()
    assert windows.set_click_through(stand_in, True) is True and window.ignoresMouseEvents()
    assert not window.isVisible()


def test_what_macos_says_about_motion_and_the_screen_is_a_plain_yes_or_no():
    from spelunking.mac import windows

    assert isinstance(windows.reduce_motion(), bool)
    assert isinstance(windows.screen_dark(), bool)


def test_bar_styling_and_click_through_reach_the_real_window():
    from spelunking.mac import windows

    stand_in = WidgetStandIn()
    assert windows.style_bar(stand_in) is True
    window = stand_in.window
    assert window.level() == windows.BAR_LEVEL == windows.OVERLAY_LEVEL + 2
    assert not window.ignoresMouseEvents()
    assert windows.set_click_through(stand_in, True) is True and window.ignoresMouseEvents()
    assert windows.set_click_through(stand_in, False) is True and not window.ignoresMouseEvents()
    assert isinstance(windows.window_number(stand_in), int)
    assert not window.isVisible()


def test_secure_input_probe_answers_yes_or_no():
    from spelunking.mac import perms

    assert perms.secure_input_on() in (True, False)


def test_the_controller_reports_a_password_field(monkeypatch):
    from spelunking.control import SECURE_INPUT
    from spelunking.mac import perms
    from spelunking.mac.input import QuartzController

    ctl = QuartzController(post=lambda ev: None, sleep=lambda s: None)
    monkeypatch.setattr(perms, "secure_input_on", lambda: True)
    assert ctl.blocked() == SECURE_INPUT
    monkeypatch.setattr(perms, "secure_input_on", lambda: False)
    assert ctl.blocked() == ""


def test_check_notes_when_secure_keyboard_entry_is_on(monkeypatch):
    from spelunking.mac import perms

    monkeypatch.setattr(perms, "secure_input_on", lambda: True)
    results, code = mac_checks(monkeypatch, accessibility=True, screen=True, listen=False)
    line = results["Secure input"]
    assert code == 0 and line.ok and line.warn and "will not act" in line.detail
    monkeypatch.setattr(perms, "secure_input_on", lambda: False)
    results, code = mac_checks(monkeypatch, accessibility=True, screen=True, listen=False)
    assert results["Secure input"].ok and not results["Secure input"].warn


def test_the_tap_says_whether_it_is_still_watching(monkeypatch):
    from spelunking.mac.tap import EventTap

    arbiter = InputArbiter(parse_combo("ctrl+alt+space"), on_user_activity=lambda: None,
                           on_kill=lambda: None, on_hotkey=lambda: None)
    tap = EventTap(arbiter)
    assert tap.watching() is False  # never started
    state = {"enabled": True, "comes_back": True, "switched_on": 0}

    def switch_on(port, on):
        state["switched_on"] += 1
        state["enabled"] = state["comes_back"]

    monkeypatch.setattr(Quartz, "CGEventTapIsEnabled", lambda port: state["enabled"])
    monkeypatch.setattr(Quartz, "CGEventTapEnable", switch_on)
    tap.available, tap._tap = True, object()
    assert tap.watching() is True and state["switched_on"] == 0
    state["enabled"] = False  # macOS switched a slow tap off
    assert tap.watching() is True and state["switched_on"] == 1
    state["enabled"], state["comes_back"] = False, False
    assert tap.watching() is False


def test_a_modifier_held_on_its_own_reaches_the_arbiter():
    import Quartz

    from spelunking.mac.input import MAGIC
    from spelunking.mac.tap import EVENT_MASK, raw_event

    assert EVENT_MASK & Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged)
    down = raw_event(Quartz.kCGEventFlagsChanged, 61, Quartz.kCGEventFlagMaskAlternate | 0x40, 0, 0, 0, 0, 1.0)
    assert (down.kind, down.key, down.down) == ("modifier", "right_option", True)
    up = raw_event(Quartz.kCGEventFlagsChanged, 61, 0x100, 0, 0, 0, 0, 2.0)
    assert (up.key, up.down) == ("right_option", False)
    assert raw_event(Quartz.kCGEventFlagsChanged, 61, 0x40, MAGIC, 0, 0, 0, 1.0).synthetic is True
