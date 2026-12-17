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


def mouse(orb, kind, local, buttons):
    """Send the orb a mouse event at a point given in its own coordinates."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    pos = QPointF(local)
    glob = QPointF(orb.mapToGlobal(local))
    button = Qt.MouseButton.LeftButton if kind != QtCore.QEvent.Type.MouseMove else Qt.MouseButton.NoButton
    QtWidgets.QApplication.sendEvent(orb, QMouseEvent(kind, pos, glob, button, buttons, Qt.KeyboardModifier.NoModifier))


def drag(orb, start, steps):
    """Press on `start`, move by each (dx, dy) in turn, measured from the press, then let go."""
    held, free = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
    origin = orb.pos()
    mouse(orb, QtCore.QEvent.Type.MouseButtonPress, start, held)
    for dx, dy in steps:
        # the window may have moved under the pointer: work out where the pointer is now
        target = origin + start + QtCore.QPoint(dx, dy)
        mouse(orb, QtCore.QEvent.Type.MouseMove, target - orb.pos(), held)
    end = origin + start + QtCore.QPoint(*steps[-1]) if steps else origin + start
    mouse(orb, QtCore.QEvent.Type.MouseButtonRelease, end - orb.pos(), free)


SCREEN = QtCore.QRect(0, 25, 1920, 1055)


def test_dragging_the_ball_moves_the_orb_and_is_not_a_click(app):
    orb = make_orb()
    orb.place(SCREEN)
    start = orb.pos()
    clicks, moving, dropped = record(orb.clicked), record(orb.dragged), record(orb.dropped)
    drag(orb, QtCore.QPoint(92, 92), [(-40, -30), (-300, -200)])
    assert orb.pos() == start + QtCore.QPoint(-300, -200)
    assert clicks == [] and len(moving) == 2 and len(dropped) == 1


def test_a_small_wobble_is_still_a_click(app):
    orb = make_orb()
    orb.place(SCREEN)
    start = orb.pos()
    clicks, dropped = record(orb.clicked), record(orb.dropped)
    drag(orb, QtCore.QPoint(92, 92), [(2, -3)])
    assert orb.pos() == start and len(clicks) == 1 and dropped == []


def test_a_drag_stops_at_the_edge_of_the_screen(app):
    orb = make_orb()
    orb.place(SCREEN)
    drag(orb, QtCore.QPoint(92, 92), [(-5000, -5000)])
    assert orb.pos() == QtCore.QPoint(0, 25)


def test_a_press_off_the_ball_drags_nothing(app):
    orb = make_orb()
    orb.place(SCREEN)
    start = orb.pos()
    drag(orb, QtCore.QPoint(4, 4), [(-200, -200)])
    assert orb.pos() == start


def test_the_orb_can_be_put_at_a_given_spot_and_is_kept_on_the_screen(app):
    orb = make_orb()
    orb.place(SCREEN, QtCore.QPoint(300, 400))
    assert orb.pos() == QtCore.QPoint(300, 400)
    orb.place(SCREEN, QtCore.QPoint(9000, 400))
    assert orb.pos() == QtCore.QPoint(1920 - 184, 400)


def test_a_frame_stuck_past_the_stop_does_not_draw_beside_the_new_thread(app, monkeypatch):
    import threading

    from spelunking.ui.orb import OrbWindow

    orb = OrbWindow(disc_texture(), "full")
    stuck, entered, real = threading.Event(), threading.Event(), orb._renderer.frame

    def frame(dt, look):
        if not entered.is_set():
            entered.set()
            stuck.wait(10)
        return real(dt, look)

    monkeypatch.setattr(orb._renderer, "frame", frame)
    orb.start()
    old = orb._thread
    assert entered.wait(2)
    orb.set_motion("calm")           # gives up on the stuck frame and starts a new thread
    try:
        stuck.set()
        old.join(2)
        assert not old.is_alive() and orb._thread is not old
    finally:
        orb.stop()
