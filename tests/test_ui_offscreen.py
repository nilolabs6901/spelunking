"""The bar, overlay, bridge and settings, rendered without a display."""

import os
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6.QtWidgets")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

from spelunking.config import Config  # noqa: E402
from spelunking.geometry import ScreenGeometry  # noqa: E402
from spelunking.usage import TaskUsage  # noqa: E402

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)
Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    plugins = Path(QtCore.QLibraryInfo.path(QtCore.QLibraryInfo.LibraryPath.PluginsPath)) / "platforms"
    if not any("offscreen" in p.name for p in plugins.glob("*")):
        pytest.skip("the Qt offscreen platform plugin is not installed")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def record(signal):
    got = []
    signal.connect(lambda *args: got.append(args[0] if len(args) == 1 else args))
    return got


def alpha(image, x, y):
    return image.pixelColor(int(x), int(y)).alpha()


def rgb(image, x, y):
    c = image.pixelColor(int(x), int(y))
    return (c.red(), c.green(), c.blue())


# -- bar ----------------------------------------------------------------------


def make_bar():
    from spelunking.ui.bar import CommandBar

    return CommandBar(Config())


def test_bar_emits_submitted_and_clears_input(app):
    bar = make_bar()
    got = record(bar.submitted)
    bar.input.setText("  open Safari ")
    QtTest.QTest.keyClick(bar.input, Key.Key_Return)
    assert got == ["open Safari"] and bar.input.text() == ""


def test_bar_ignores_empty_submit(app):
    bar = make_bar()
    got = record(bar.submitted)
    bar.input.setText("   ")
    QtTest.QTest.keyClick(bar.input, Key.Key_Return)
    assert got == []


def test_bar_confirm_row_emits_approved_and_denied(app):
    bar = make_bar()
    approved, denied = record(bar.approved), record(bar.denied)
    assert bar.confirm_panel.isHidden()
    bar.show_confirm("Send the email to Sam?")
    assert not bar.confirm_panel.isHidden()
    assert "Send the email to Sam?" in bar.confirm_text.text()
    bar.approve_button.click()
    bar.deny_button.click()
    assert len(approved) == 1 and len(denied) == 1
    bar.hide_confirm()
    assert bar.confirm_panel.isHidden()


def test_bar_state_drives_the_stop_button_and_placeholder(app):
    bar = make_bar()
    bar.set_state("idle")
    assert bar.stop_button.isHidden() and "Ask" in bar.input.placeholderText()
    for state in ("starting", "thinking", "acting", "paused", "confirm"):
        bar.set_state(state)
        assert not bar.stop_button.isHidden(), state
    bar.set_state("acting")
    assert "steer" in bar.input.placeholderText().lower()
    for state in ("stopped", "error", "idle"):
        bar.set_state(state)
        assert bar.stop_button.isHidden(), state


def test_bar_says_what_spelunking_is_doing(app):
    bar = make_bar()
    bar.set_state("acting")
    bar.set_activity("type_text")
    assert "Typing" in bar.input.placeholderText()
    bar.set_activity("some_new_tool")
    assert "Working" in bar.input.placeholderText()
    bar.set_state("paused")
    assert "control" in bar.input.placeholderText()


def test_bar_buttons_emit(app):
    bar = make_bar()
    stops, mics, settings = record(bar.stop_clicked), record(bar.mic_toggled), record(bar.settings_clicked)
    bar.set_state("acting")
    bar.stop_button.click()
    bar.mic_button.click()
    bar.mic_button.click()
    bar.settings_button.click()
    assert len(stops) == 1 and mics == [True, False] and len(settings) == 1


def test_set_mic_updates_the_button_without_emitting(app):
    bar = make_bar()
    mics = record(bar.mic_toggled)
    bar.set_mic(True)
    bar.set_level(-12.0)
    assert bar.mic_button.isChecked() and mics == []


def test_bar_notice_shows_and_hides(app):
    bar = make_bar()
    assert bar.notice.isHidden()
    bar.set_notice("Screen Recording is off.")
    assert not bar.notice.isHidden() and "Screen Recording" in bar.notice_text.text()
    bar.set_notice("")
    assert bar.notice.isHidden()


def test_bar_reports_input_focus(app):
    bar = make_bar()
    focus = record(bar.focus_changed)
    app.sendEvent(bar.input, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn))
    app.sendEvent(bar.input, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut))
    assert focus == [True, False]


def test_escape_clears_text_then_dismisses(app):
    bar = make_bar()
    dismissed = record(bar.dismissed)
    bar.input.setText("half typed")
    QtTest.QTest.keyClick(bar.input, Key.Key_Escape)
    assert bar.input.text() == "" and dismissed == []
    QtTest.QTest.keyClick(bar.input, Key.Key_Escape)
    assert len(dismissed) == 1


def test_bar_sits_bottom_center_clear_of_the_screen_edge():
    from spelunking.ui.bar import bar_position

    point = bar_position(QtCore.QRect(0, 0, 1920, 1080), QtCore.QSize(600, 56))
    assert point.x() == 660
    assert 1080 - 200 <= point.y() + 56 <= 1080 - 90


def test_bar_renders_to_an_image(app):
    bar = make_bar()
    bar.show_confirm("Send the email to Sam?")
    bar.set_notice("Claude usage is at 92% of the 5-hour limit.")
    image = bar.render_image()
    assert image.width() == bar.width() and image.height() > 100
    assert alpha(image, image.width() // 2, image.height() - 28) > 150  # the pill
    assert alpha(image, 1, 1) == 0  # rounded corner stays clear


# -- overlay ------------------------------------------------------------------


def make_overlay():
    from spelunking.ui.overlay import Overlay

    clock = Clock()
    return Overlay(GEO, clock=clock), clock


def test_overlay_covers_the_display_and_lets_clicks_through(app):
    overlay, _ = make_overlay()
    assert (overlay.width(), overlay.height()) == (1920, 1080)
    assert overlay.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert overlay.windowFlags() & QtCore.Qt.WindowType.WindowTransparentForInput


def test_overlay_renders_caption_and_annotations_to_png(app, tmp_path):
    overlay, clock = make_overlay()
    empty = overlay.render_image()
    assert (empty.width(), empty.height()) == (1920, 1080)
    assert all(alpha(empty, x, y) == 0 for x, y in ((10, 10), (960, 540), (960, 900)))
    overlay.caption("Opening Safari to look up the weather.", "info")
    overlay.annotate("circle", (300.0, 300.0, 40.0), "Click here", 6.0)
    overlay.annotate("box", (600.0, 200.0, 800.0, 320.0), None, 6.0)
    overlay.annotate("arrow", (1000.0, 600.0, 1200.0, 500.0), None, 6.0)
    overlay.annotate("label", (1400.0, 300.0), "Your inbox", 6.0)
    clock.t += 0.5
    path = tmp_path / "overlay.png"
    overlay.render_to(path)
    image = QtGui.QImage(str(path))
    assert path.stat().st_size > 1000 and (image.width(), image.height()) == (1920, 1080)
    assert alpha(image, 340, 300) > 150   # on the circle
    assert alpha(image, 300, 300) == 0    # a ring, not a disc: the target stays visible
    assert alpha(image, 700, 200) > 150   # top edge of the box
    assert alpha(image, 700, 260) == 0    # inside the box stays clear
    assert alpha(image, 1100, 550) > 150  # along the arrow
    panel = overlay.caption_rect()
    assert alpha(image, panel.center().x(), panel.top() + 5) > 150


def test_overlay_annotations_expire(app):
    overlay, clock = make_overlay()
    overlay.annotate("circle", (300.0, 300.0, 40.0), None, 2.0)
    overlay.annotate("box", (10.0, 10.0, 50.0, 50.0), None, 10.0)
    assert len(overlay.annotations) == 2
    clock.t += 2.5
    overlay.tick()
    assert len(overlay.annotations) == 1
    overlay.clear_annotations()
    assert overlay.annotations == []


def test_overlay_skips_shapes_it_cannot_draw(app):
    overlay, _ = make_overlay()
    overlay.annotate("blob", (1.0, 2.0), None, 5.0)
    overlay.annotate("box", (1.0, 2.0), None, 5.0)
    overlay.annotate("label", (1.0, 2.0), None, 5.0)
    assert overlay.annotations == []


def test_overlay_caption_expires(app):
    overlay, clock = make_overlay()
    overlay.caption("Done.", "info")
    assert overlay.caption_text == "Done."
    clock.t += 60
    overlay.tick()
    assert overlay.caption_text is None
    assert alpha(overlay.render_image(), 960, 900) == 0


def test_overlay_caption_sits_above_the_bar(app):
    overlay, _ = make_overlay()
    overlay.set_caption_anchor(900)
    overlay.caption("A caption long enough to wrap onto a second line " * 4, "info")
    panel = overlay.caption_rect()
    assert panel.bottom() <= 900 and panel.width() <= 800
    assert abs(panel.center().x() - 960) <= 1


def test_overlay_caption_can_be_restyled(app):
    overlay, clock = make_overlay()
    overlay.caption("Done.", "info")
    overlay.set_caption_style("yellow", "#102030")
    clock.t += 0.5
    image = overlay.render_image()
    panel = overlay.caption_rect()
    r, g, b = rgb(image, panel.left() + 6, panel.center().y())
    assert abs(r - 0x10) <= 6 and abs(g - 0x20) <= 6 and abs(b - 0x30) <= 6
    overlay.set_caption_style("not a color", None)  # ignored
    assert rgb(overlay.render_image(), panel.left() + 6, panel.center().y()) == (r, g, b)


def test_overlay_cursor_halo_fades_away(app):
    from spelunking.ui.overlay import HALO_RADIUS

    overlay, clock = make_overlay()
    overlay.cursor(500.0, 400.0, True)
    clock.t += 0.1
    assert alpha(overlay.render_image(), 500 + HALO_RADIUS, 400) > 0
    clock.t += 5
    overlay.tick()
    assert alpha(overlay.render_image(), 500 + HALO_RADIUS, 400) == 0


def test_overlay_border_follows_state(app):
    overlay, _ = make_overlay()
    overlay.set_state("acting")
    acting = overlay.render_image()
    assert alpha(acting, 1, 540) > 0 and alpha(acting, 960, 540) == 0
    overlay.set_state("paused")
    paused = overlay.render_image()
    assert alpha(paused, 1, 540) > 0 and rgb(paused, 1, 540) != rgb(acting, 1, 540)
    overlay.set_state("idle")
    assert alpha(overlay.render_image(), 1, 540) == 0


def test_overlay_animates_only_while_something_changes(app):
    overlay, clock = make_overlay()
    assert not overlay.animating
    overlay.annotate("circle", (300.0, 300.0, 40.0), None, 6.0)
    assert overlay.animating  # fading in
    clock.t += 1.0
    overlay.tick()
    assert not overlay.animating  # steady
    clock.t += 4.8
    overlay.tick()
    assert overlay.animating  # fading out
    clock.t += 1.0
    overlay.tick()
    assert not overlay.animating and overlay.annotations == []


# -- bridge -------------------------------------------------------------------


def test_bridge_forwards_listener_calls_as_signals(app):
    from spelunking.ui.bridge import UiBridge

    bridge = UiBridge()
    names = ("state", "text", "tool", "done", "error", "limit", "confirm", "confirm_done", "heard",
             "caption_sig", "annotate_sig", "clear_sig", "cursor_sig", "style_sig", "level", "usage")
    seen = {name: record(getattr(bridge, name)) for name in names}
    bridge.on_state("acting")
    bridge.on_text("hi")
    bridge.on_tool("click", {"x": 1, "y": 2})
    bridge.on_done(True, None)
    bridge.on_done(False, "It failed.")
    bridge.on_error("boom")
    bridge.on_limit("five_hour", 0.92, "allowed_warning")
    bridge.on_limit("five_hour", 0.30, "allowed")  # nothing worth showing
    bridge.on_confirm("Send it?")
    bridge.on_confirm_done()
    bridge.on_heard("open mail")
    bridge.caption("c", "info")
    bridge.annotate("circle", (1.0, 2.0, 3.0), "l", 4.0)
    bridge.clear_annotations()
    bridge.cursor(1.0, 2.0, True)
    bridge.set_caption_style("white", None)
    bridge.on_level(-20.0)
    bridge.on_usage(TaskUsage(0.002, 6100, "x"))
    assert seen["usage"] == [TaskUsage(0.002, 6100, "x")]
    assert seen["state"] == ["acting"] and seen["text"] == ["hi"] and seen["tool"] == ["click"]
    assert seen["done"] == [(True, ""), (False, "It failed.")]
    assert seen["error"] == ["boom"]
    assert len(seen["limit"]) == 1 and "92%" in seen["limit"][0]
    assert seen["confirm"] == ["Send it?"] and len(seen["confirm_done"]) == 1
    assert seen["heard"] == ["open mail"]
    assert seen["caption_sig"] == [("c", "info")]
    assert seen["annotate_sig"] == [("circle", (1.0, 2.0, 3.0), "l", 4.0)]
    assert len(seen["clear_sig"]) == 1 and seen["cursor_sig"] == [(1.0, 2.0, True)]
    assert seen["style_sig"] == [("white", None)] and seen["level"] == [-20.0]


def test_limit_message_wording():
    from spelunking.ui.bridge import limit_message

    warning = limit_message("five_hour", 0.92, "allowed_warning")
    assert warning == "Claude usage is at 92% of the 5-hour limit."
    reached = limit_message("seven_day", 1.0, "rejected")
    assert reached == "Claude usage has reached the weekly limit. Spelunking can carry on when it resets."
    assert limit_message("five_hour", 0.3, "allowed") == ""
    assert limit_message(None, None, "allowed_warning") == "Claude usage is close to its limit."
    # Paid extra usage is worth a line although nothing is refused: someone is billed from here on.
    extra = limit_message("overage", None, "allowed")
    assert extra == "Claude Code reports paid extra usage. From here on, Anthropic bills what tasks use."
    assert limit_message("overage", 0.5, "allowed_warning") == "Claude usage is at 50% of the extra usage limit."
    # The notice says what Claude Code reported. It does not assume how the user signed in.
    assert "plan" not in (warning + reached + extra).lower()
    assert "\u2014" not in warning + reached + extra


# -- settings -----------------------------------------------------------------


def test_settings_dialog_round_trips_config(app):
    from spelunking.ui.settings import SettingsDialog

    cfg = Config(custom_instructions="Be brief.", model_tier="smart", mouse_speed="fast",
                 hotkey="cmd+shift+k", voice_on_start=True, idle_resume_s=2.5)
    dialog = SettingsDialog(cfg)
    assert dialog.result_config() == cfg
    dialog.instructions.setPlainText("Use Safari.")
    dialog.set_tier("fast")
    dialog.set_speed("slow")
    dialog.hotkey.setText("Ctrl+Alt+R")
    dialog.voice.setChecked(False)
    assert dialog.usage.isChecked() and dialog.usage.text() == "Show usage on the bar"
    dialog.usage.setChecked(False)
    out = dialog.result_config()
    assert out.show_usage is False and cfg.show_usage is True
    assert (out.custom_instructions, out.model_tier, out.mouse_speed, out.hotkey, out.voice_on_start) == (
        "Use Safari.", "fast", "slow", "ctrl+alt+r", False)
    assert out.idle_resume_s == 2.5 and out.model_smart == cfg.model_smart
    assert cfg.model_tier == "smart" and cfg.custom_instructions == "Be brief."


def test_settings_dialog_keeps_the_old_hotkey_when_the_new_one_is_unusable(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    dialog.hotkey.setText("shift+a")
    assert dialog.result_config().hotkey == "ctrl+alt+space"
    assert dialog.hotkey_problem.text()
    dialog.hotkey.setText("cmd+shift+k")
    assert dialog.hotkey_problem.text() == ""
    assert dialog.result_config().hotkey == "cmd+shift+k"


def test_settings_dialog_offers_to_quit(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    assert dialog.quit_requested is False
    dialog.quit_button.click()
    assert dialog.quit_requested is True


# -- the usage line ---------------------------------------------------------------


def test_the_usage_line_shows_inside_the_pill_and_never_changes_its_size(app):
    bar = make_bar()
    size, hint = bar.pill.size(), bar.sizeHint()
    assert bar.usage_text.isHidden()
    bar.set_usage("Last task about $0.002 · $0.04 since launch · " + "x" * 300)
    assert not bar.usage_text.isHidden() and bar.usage_text.parent() is bar.pill
    assert bar.pill.size() == size and bar.sizeHint() == hint
    bar.set_usage("")
    assert bar.usage_text.isHidden()


def test_a_long_usage_line_leaves_the_buttons_and_the_bar_where_they_were(app):
    bar = make_bar()
    bar.set_state("acting")  # the stop button shows, so the line has the least room
    bar.place(QtCore.QRect(0, 0, 1920, 1080))
    before = bar.render_image()

    def places():
        return (bar.pos(), bar.size(), bar.dot.geometry(), bar.stop_button.geometry(),
                bar.mic_button.geometry(), bar.settings_button.geometry())

    was = places()
    bar.set_usage("Last task about $0.002 · $0.04 since launch · " + "x" * 300)
    after = bar.render_image()
    assert places() == was and after.size() == before.size()
    line = bar.usage_text.geometry()
    assert line.width() > 100 and line.right() < bar.stop_button.geometry().left()
    assert bar.pill.rect().contains(line) and line.top() >= bar.input.geometry().bottom()
    # The line is painted, in dim text under the input, and the row of buttons is untouched.
    y = line.center().y() + bar.pill.y()
    lit = [x for x in range(bar.pill.x() + line.left(), bar.pill.x() + line.right())
           if rgb(after, x, y) != rgb(before, x, y)]
    assert lit, "nothing was painted where the usage line is"
    button = bar.settings_button.geometry().translated(bar.pill.pos())
    for x in range(button.left(), button.right(), 3):
        for yy in range(button.top(), button.bottom(), 3):
            assert rgb(after, x, yy) == rgb(before, x, yy)


def test_the_usage_line_keeps_its_whole_text_and_ends_in_an_ellipsis_when_it_does_not_fit(app):
    bar = make_bar()
    long = "Last task about $0.002 · $0.04 since launch · " + "billed to your API account " * 12
    bar.set_usage(long)
    bar.render_image()
    assert bar.usage_text.text() == long
    assert bar.usage_text.shown_text().endswith("\u2026") and len(bar.usage_text.shown_text()) < len(long)
    short = "Last task about $0.002 · $0.04 since launch · billed to your API account"
    bar.set_usage(short)
    bar.render_image()
    assert bar.usage_text.shown_text() == short


def test_the_idle_bar_looks_the_same_with_and_without_the_usage_feature_in_use(app):
    from spelunking.ui.bar import PILL_HEIGHT

    bar = make_bar()
    plain = bar.render_image()
    # The text field sits where it always did: centered in the pill.
    assert bar.input.geometry().y() == (PILL_HEIGHT - bar.input.height()) // 2
    bar.set_usage("Last task about $0.002 · $0.04 since launch · x")
    with_line = bar.render_image()
    assert bar.input.geometry().bottom() < bar.usage_text.geometry().top() + 1
    assert bar.usage_text.geometry().bottom() < PILL_HEIGHT - 4
    bar.set_usage("")
    again = bar.render_image()
    assert plain.size() == again.size() == with_line.size() and plain == again and plain != with_line


def test_settings_use_their_own_wording(app):
    from PySide6.QtWidgets import QLabel
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    labels = {label.text() for label in dialog.findChildren(QLabel)}
    assert {"Standing instructions", "Pointer speed"} <= labels
    assert not {"Custom instructions", "Mouse speed"} & labels
    assert dialog.windowTitle() == "Spelunking Settings"
    assert any(text.endswith("is slower and costs more.") for text in labels)
    assert not any("your plan" in text for text in labels)


def test_settings_carry_the_orb_and_voice_choices(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    assert dialog.orb.isChecked() and dialog.motion.currentData() == "full"
    assert dialog.answer_to.currentData() == "name" and dialog.quiet_on_calls.isChecked()
    assert dialog.orb_small.isChecked()
    dialog.orb_small.setChecked(False)
    dialog.orb.setChecked(False)
    dialog.motion.setCurrentIndex(dialog.motion.findData("still"))
    dialog.answer_to.setCurrentIndex(dialog.answer_to.findData("smart"))
    dialog.name.setText("Jarvis")
    dialog.spellings.setText("jarvis, jervis")
    dialog.quiet_on_calls.setChecked(False)
    out = dialog.result_config()
    assert (out.orb, out.orb_motion, out.voice_addressing) == (False, "still", "smart")
    assert out.orb_small_when_idle is False
    hints = " ".join(label.text() for label in dialog.findChildren(QtWidgets.QLabel))
    assert "Anything said near the Mac then counts" not in hints      # the window weighs what it hears
    assert (out.voice_name, out.voice_name_spellings, out.voice_quiet_on_calls) == ("jarvis", "jarvis, jervis", False)


def test_a_bad_name_is_not_saved_and_says_why(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config(voice_name="jarvis"))
    dialog.name.setText("x")
    assert dialog.name_problem.text() and dialog.result_config().voice_name == "jarvis"


def test_the_bar_sits_higher_when_the_orb_is_under_it(app):
    from spelunking.ui.bar import ORB_LIFT, bar_position

    area, size = QtCore.QRect(0, 0, 1920, 1080), QtCore.QSize(600, 56)
    assert ORB_LIFT == 163
    assert bar_position(area, size) == QtCore.QPoint(660, 1080 - 104 - 56)
    assert bar_position(area, size, lift=ORB_LIFT) == QtCore.QPoint(660, 1080 - 104 - 163 - 56)


def test_glass_is_off_until_asked_for(app):
    bar = make_bar()
    r, g, b = rgb(bar.render_image(), 450, 8)
    assert abs(b - r) <= 6
    bar.set_glass(True)
    r, g, b = rgb(bar.render_image(), 450, 8)
    assert b > r + 15


def test_reveal_folds_without_hiding_the_window(app):
    bar = make_bar()
    bar.show()
    got = record(bar.shown_changed)
    bar.reveal(False, animate=False)
    assert bar.isVisible() and bar.revealed is False and bar.windowOpacity() == 0.0
    bar.set_base_opacity(0.62)
    bar.reveal(True, animate=False)
    assert bar.revealed is True and abs(bar.windowOpacity() - 0.62) < 0.01
    assert got == [False, True]


def test_asking_for_the_bar_during_the_fade_out_ends_shown(app):       # Review Focus 5
    import time

    bar = make_bar()
    bar.show()
    bar.reveal(False, animate=True)
    bar.focus_input()
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
    assert bar.revealed is True and bar.windowOpacity() == 1.0


def test_the_voice_hint_shows_inside_the_question_only(app):
    bar = make_bar()
    bar.set_voice_hint('Say "Spelunking, yes", or click Approve.')
    assert bar.confirm_hint.text() == 'Say "Spelunking, yes", or click Approve.'
    assert bar.confirm_hint.parent() is bar.confirm_panel and bar.confirm_panel.isHidden()
    bar.show_confirm("Send it?")
    assert not bar.confirm_hint.isHidden()
    bar.set_voice_hint("")
    assert bar.confirm_hint.isHidden() and bar.confirm_hint.text() == ""


def test_the_microphone_button_shows_when_it_is_yielding(app):
    bar = make_bar()
    bar.set_mic(True)
    before = bar.mic_button.grab().toImage()
    bar.set_mic_yielding(True, "Another app has the microphone (us.zoom.xos). Say the name first.")
    assert bar.mic_button.paused is True
    assert bar.mic_button.toolTip() == "Another app has the microphone (us.zoom.xos). Say the name first."
    assert bar.mic_button.grab().toImage() != before
    bar.set_mic_yielding(False)
    assert bar.mic_button.paused is False and bar.mic_button.toolTip() == "Microphone"
    assert bar.mic_button.grab().toImage() == before


def test_settings_say_which_judge_smart_uses(app):
    from spelunking.ui.settings import SettingsDialog

    def hints(dialog):
        return [label.text() for label in dialog.findChildren(QtWidgets.QLabel)]

    assert any(text.endswith("Smart uses: built-in rules.") for text in hints(SettingsDialog(Config(), judge="rules")))
    assert not any("Smart uses" in text for text in hints(SettingsDialog(Config())))


def test_settings_say_which_extra_spellings_will_not_count(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config(voice_name="jarvis"))
    assert dialog.spellings_problem.text() == ""
    dialog.spellings.setText("jervis, a, stop")
    assert dialog.spellings_problem.text() == "Left out: a, stop. A spelling follows the same rules as the name."
    dialog.spellings.setText("jervis, jarvi")
    assert dialog.spellings_problem.text() == ""


def test_settings_offer_the_key_to_hold_to_talk(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    assert dialog.talk_key.currentData() == "right_option"
    dialog.talk_key.setCurrentIndex(dialog.talk_key.findData("off"))
    assert dialog.result_config().talk_key == "off"


def test_settings_offer_how_long_to_keep_listening(app):
    from spelunking.ui.settings import SettingsDialog

    dialog = SettingsDialog(Config())
    assert dialog.keep_listening.currentData() == 20
    dialog.keep_listening.setCurrentIndex(dialog.keep_listening.findData(60))
    assert dialog.result_config().keep_listening_s == 60
