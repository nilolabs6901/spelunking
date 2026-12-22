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
    monkeypatch.setattr(orb._renderer, "frame", lambda *args, **kw: 1 / 0)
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

    def frame(dt, look, small=False):
        if not entered.is_set():
            entered.set()
            stuck.wait(10)
        return real(dt, look, small=small)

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


# -- small while it waits, full size in use --

class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def resting_orb(motion="still", spot=None):
    from spelunking.ui.orb import OrbWindow

    orb = OrbWindow(disc_texture(), motion, small_when_idle=True)
    orb._clock = Clock()
    orb.place(SCREEN, spot)
    return orb


def later(orb, seconds):
    orb._clock.t += seconds
    orb._resize()


def test_it_rests_small_and_is_full_size_in_use(app):
    from spelunking.ui.orb import REST_SCALE

    orb = resting_orb("full")
    assert orb.scale == REST_SCALE and 0.3 < REST_SCALE < 0.5
    sizes = []
    orb.set_state("thinking")
    for _ in range(60):
        later(orb, 0.01)
        sizes.append(orb.scale)
    assert sizes[0] < 0.6 and orb.scale == 1.0              # it grows, it does not jump
    assert 1.0 < max(sizes) < 1.06                          # and lands with a little spring
    orb.set_state("idle")
    later(orb, 0.5)
    assert orb.scale == 1.0                                 # a pause between two steps does not shrink it
    later(orb, 1.5)
    later(orb, 0.2)
    assert REST_SCALE < orb.scale < 1.0
    later(orb, 1.0)
    assert orb.scale == REST_SCALE


def test_what_counts_as_in_use(app):
    for use, stop in ((lambda o: o.set_awake(True), lambda o: o.set_awake(False)),
                      (lambda o: o.set_open(True), lambda o: o.set_open(False)),
                      (lambda o: o.flare(), lambda o: None),
                      (lambda o: o.set_state("confirm"), lambda o: o.set_state("stopped")),
                      (lambda o: o.set_state("paused"), lambda o: o.set_state("idle"))):
        orb = resting_orb()
        use(orb)
        assert orb.scale == 1.0                             # with motion still, the size changes at once
        stop(orb)
        later(orb, 0.7)
        later(orb, 5.0)
        assert orb.scale < 0.5
    orb = resting_orb()
    orb.set_mic(True)
    orb.set_level(-10.0)                                    # sound in the room is not someone calling it
    assert orb.scale < 0.5


def test_without_the_setting_it_never_changes_size(app):
    orb = make_orb("still")
    orb._clock = Clock()
    later(orb, 60.0)
    assert orb.scale == 1.0
    orb.set_small_when_idle(True)
    later(orb, 9.0)
    assert orb.scale < 0.5
    orb.set_small_when_idle(False)
    assert orb.scale == 1.0


def test_at_rest_only_the_small_ball_is_drawn_and_takes_a_click(app):
    orb = resting_orb(spot=QtCore.QPoint(868, 460))         # near the middle of the screen
    img = orb.render_image()
    assert img.size() == QtCore.QSize(184, 184)             # the window itself keeps its size
    assert alpha(img, 92, 92) >= 235 and alpha(img, 92, 40) == 0 and alpha(img, 140, 92) == 0
    middle = orb.pos() + QtCore.QPoint(92, 92)
    assert orb.covers(middle) and not orb.covers(middle + QtCore.QPoint(50, 0))
    got = record(orb.clicked)
    QtTest.QTest.mouseClick(orb, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(142, 92))
    QtTest.QTest.mouseClick(orb, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(92, 92))
    assert len(got) == 1
    assert orb.covers(middle + QtCore.QPoint(20, 0))        # still easy to hit


def test_in_a_corner_it_rests_in_the_corner_and_grows_out_of_it(app):
    orb = resting_orb(spot=QtCore.QPoint(9000, 9000))       # bottom right
    small = orb.ball()
    corner = QtCore.QPoint(1920, 25 + 1055)
    assert corner.x() - small.right() <= 2 and corner.y() - small.bottom() <= 2
    assert SCREEN.contains(small.center().toPoint())
    img = orb.render_image()
    at = (small.center().toPoint() - orb.pos())
    assert alpha(img, at.x(), at.y()) >= 235 and alpha(img, 92, 92) < 60
    orb.set_awake(True)
    assert orb.ball().center().toPoint() == orb.pos() + QtCore.QPoint(92, 92)
    assert orb.pos() == QtCore.QPoint(1920 - 184, 25 + 1055 - 184)


def test_a_small_orb_is_dragged_by_the_ball_and_reaches_every_edge(app):
    orb = resting_orb(spot=QtCore.QPoint(9000, 9000))
    held, free = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
    at = orb.ball().center().toPoint()
    mouse(orb, QtCore.QEvent.Type.MouseButtonPress, at - orb.pos(), held)
    for target in (QtCore.QPoint(1500, 700), QtCore.QPoint(900, 500), QtCore.QPoint(400, 300)):
        mouse(orb, QtCore.QEvent.Type.MouseMove, target - orb.pos(), held)
        gap = orb.ball().center().toPoint() - target
        assert gap.manhattanLength() <= 3                   # the ball stays under the pointer
    mouse(orb, QtCore.QEvent.Type.MouseMove, QtCore.QPoint(-500, 300) - orb.pos(), held)
    assert orb.ball().left() <= 1
    mouse(orb, QtCore.QEvent.Type.MouseButtonRelease, QtCore.QPoint(-500, 300) - orb.pos(), free)
    later(orb, 0.0)
    later(orb, 9.0)
    assert orb.scale < 0.5 and orb.ball().left() <= 1       # and it settles where it was let go


def test_the_mark_stays_readable_on_the_small_ball(app):
    orb = resting_orb(spot=QtCore.QPoint(868, 460))
    off = orb.render_image()
    orb.set_mic(True)
    on = orb.render_image()
    changed = [(x, y) for x in range(184) for y in range(184) if rgb(off, x, y) != rgb(on, x, y)]
    wide = max(x for x, _ in changed) - min(x for x, _ in changed)
    assert 11 <= wide <= 18


def test_at_rest_it_draws_the_small_frame_and_in_use_the_full_one(app):
    orb = resting_orb("full")
    orb._clock = time.monotonic
    orb.start()
    try:
        assert pump(lambda: orb.frames >= 2)
        assert orb._image.width() < 120
        orb.set_awake(True)
        assert pump(lambda: orb._image.width() == 184)
        assert pump(lambda: orb.scale == 1.0)               # its own timer carries the change
    finally:
        orb.stop()
