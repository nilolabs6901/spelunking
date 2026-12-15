from spelunking.arbiter import RawEvent
from spelunking.control import FakeController
from spelunking.geometry import ScreenGeometry
from spelunking.screen import FakeScreen
from spelunking.selftest import run_selftest

GEO = ScreenGeometry.fit(1920, 1080, 1920, 1080)


class Bench:
    """A controller, a screen and a tap that react the way a healthy Mac would."""

    def __init__(self, tap_starts=True, own_events_tagged=True, moves_arrive=True,
                 user_moves=True, user_presses_escape=True):
        self.now = 0.0
        self.lines = []
        self.controller = FakeController()
        self.controller.pos = (1900.0, 1070.0)
        self.screen = FakeScreen(GEO)
        self.arbiter = None
        self.stopped = False
        self.tap_starts = tap_starts
        self.user_moves = user_moves
        self.user_presses_escape = user_presses_escape
        if moves_arrive:
            self.controller.on_call = self._echo_move
        self.own_events_tagged = own_events_tagged
        self._acted = False

    def _echo_move(self, name):
        if name == "move" and self.arbiter is not None:
            self.arbiter.feed(RawEvent("mouse_move", self.own_events_tagged, self.now, dx=20, dy=0))

    def make_tap(self, arbiter):
        bench = self

        class Tap:
            available = False

            def start(self):
                self.available = bench.tap_starts
                if bench.tap_starts:
                    bench.arbiter = arbiter
                return bench.tap_starts

            def stop(self):
                bench.stopped = True

        return Tap()

    def sleep(self, seconds):
        self.now += seconds
        said = " ".join(self.lines)
        if self.arbiter is None:
            return
        if "move the mouse yourself" in said and self.user_moves:
            self.arbiter.feed(RawEvent("mouse_move", False, self.now, dx=30, dy=30))
        if "press Esc twice" in said and self.user_presses_escape:
            self.arbiter.feed(RawEvent("key_down", False, self.now, key="escape"))

    def run(self):
        return run_selftest(self.controller, self.screen, self.make_tap, out=self.lines.append,
                            sleep=self.sleep, clock=lambda: self.now)


def test_healthy_mac_passes_every_step():
    bench = Bench()
    assert bench.run() == 0
    text = "\n".join(bench.lines)
    assert text.count("ok ") >= 5 and "FAIL" not in text
    assert bench.stopped


def test_pointer_only_moves_and_ends_where_it_started():
    bench = Bench()
    bench.run()
    assert {call[0] for call in bench.controller.calls} <= {"move", "release_all"}
    moves = [call for call in bench.controller.calls if call[0] == "move"]
    assert len(moves) == 4 and moves[-1][1:3] == (1900.0, 1070.0)
    assert all(0 <= x <= 1919 and 0 <= y <= 1079 for _, x, y, _ in moves)


def test_no_tap_means_no_pointer_movement():
    bench = Bench(tap_starts=False)
    assert bench.run() == 1
    assert bench.controller.calls == []
    assert any("Accessibility" in line or "Input Monitoring" in line for line in bench.lines)


def test_untagged_own_events_are_reported():
    bench = Bench(own_events_tagged=False)
    assert bench.run() == 1
    assert any("FAIL" in line and "its own" in line for line in bench.lines)


def test_pointer_that_never_moved_is_reported():
    bench = Bench(moves_arrive=False)
    assert bench.run() == 1
    assert any("FAIL" in line and "Accessibility" in line for line in bench.lines)


def test_missing_user_input_is_reported_but_the_test_carries_on():
    bench = Bench(user_moves=False)
    assert bench.run() == 1
    text = "\n".join(bench.lines)
    assert "FAIL" in text and "press Esc twice" in text


def test_missing_escape_is_reported():
    bench = Bench(user_presses_escape=False)
    assert bench.run() == 1


def test_capture_failure_is_reported():
    bench = Bench()

    def broken():
        raise RuntimeError("Screen Recording is off for the app Spelunking was started from.")

    bench.screen.capture = broken
    assert bench.run() == 1
    assert any("FAIL" in line and "Screen Recording" in line for line in bench.lines)
