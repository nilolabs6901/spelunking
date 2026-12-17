"""The orb window, drawn offscreen."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore, QtTest  # noqa: E402

from orb_fixtures import disc_texture  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def record(signal):
    got = []
    signal.connect(lambda *args: got.append(args[0] if len(args) == 1 else args))
    return got


def alpha(img, x, y):
    return img.pixelColor(x, y).alpha()


def rgb(img, x, y):
    c = img.pixelColor(x, y)
    return (c.red(), c.green(), c.blue())


def pump(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    return False


def make_orb(motion="full"):
    from spelunking.ui.orb import OrbWindow

    return OrbWindow(disc_texture(), motion)


def test_the_orb_paints_a_ball_with_empty_corners(app):
    orb = make_orb()
    orb.tick(1 / 30)
    img = orb.render_image()
    assert img.size() == QtCore.QSize(184, 184)
    assert alpha(img, 92, 92) >= 235 and alpha(img, 2, 2) == 0 and alpha(img, 181, 181) == 0


def test_a_click_on_the_ball_is_reported_and_one_in_a_corner_is_not(app):
    orb = make_orb()
    got = record(orb.clicked)
    QtTest.QTest.mouseClick(orb, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(92, 92))
    QtTest.QTest.mouseClick(orb, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(4, 4))
    assert len(got) == 1


def test_state_colors_reach_the_picture_and_unknown_states_look_idle(app):
    from spelunking.ui.orb import look_for

    orb = make_orb("still")
    orb.set_state("confirm")
    r, g, b = rgb(orb.render_image(), 140, 92)
    assert b > r > g and orb.state == "confirm"
    orb.set_state("stopped")
    r, g, b = rgb(orb.render_image(), 140, 92)
    assert b > g > r and look_for("stopped") == look_for("idle")


def test_the_microphone_mark_shows_while_listening_and_pauses(app):
    orb = make_orb("still")
    off = orb.render_image()
    orb.set_mic(True)
    on = orb.render_image()
    orb.set_mic(True, yielding=True)
    held = orb.render_image()
    assert rgb(off, 136, 136) != rgb(on, 136, 136) and on != held and off != held
    orb.set_mic(False)
    assert orb.render_image() == off


def test_still_runs_no_thread_and_full_draws_frames(app):
    still = make_orb("still")
    still.start()
    assert still._thread is None
    full = make_orb("full")
    full.start()
    try:
        assert pump(lambda: full.frames >= 3)
    finally:
        full.stop()
    assert full._thread is None


def test_reduce_motion_means_still():
    from spelunking.ui.orb import effective_motion

    assert effective_motion("full", True) == "still" and effective_motion("calm", False) == "calm"


def test_a_dark_display_draws_nothing_new(app):
    orb = make_orb("full")
    orb.set_dark(True)
    orb.start()
    try:
        pump(lambda: False, timeout=0.3)
    finally:
        orb.stop()
    assert orb.frames == 0


def test_a_renderer_that_breaks_reports_once_and_stops(app, monkeypatch):
    orb = make_orb("full")
    got = record(orb.failed)
    monkeypatch.setattr(orb._renderer, "frame", lambda dt, look: 1 / 0)
    orb.start()
    try:
        assert pump(lambda: len(got) >= 1)
    finally:
        orb.stop()
    assert got == ["ZeroDivisionError"]


def test_the_orb_sits_bottom_center_on_the_bars_margin(app):
    orb = make_orb()
    orb.place(QtCore.QRect(0, 25, 1920, 1055))
    assert orb.pos() == QtCore.QPoint((1920 - 184) // 2, 25 + 1055 - 104 - 184)
