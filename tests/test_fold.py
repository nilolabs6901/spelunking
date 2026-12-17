from helpers import FakeClock
from spelunking.ui.fold import Fold

IDLE = dict(focused=False, has_text=False, state="idle", notice=False)
HOLDS = [dict(IDLE, focused=True), dict(IDLE, has_text=True), dict(IDLE, notice=True)] + [
    dict(IDLE, state=s) for s in ("starting", "thinking", "acting", "paused", "confirm", "error")]


def test_it_shows_while_in_use_and_for_six_seconds_after():
    for held in HOLDS:
        clock = FakeClock()
        fold = Fold(clock)
        assert fold.wanted(**IDLE) is False and fold.wanted(**held) is True
        clock.t += 5.9
        assert fold.wanted(**IDLE) is True
        clock.t += 0.2
        assert fold.wanted(**IDLE) is False


def test_stopped_counts_as_idle():
    assert Fold(FakeClock()).wanted(**dict(IDLE, state="stopped")) is False


def test_nudge_and_dismiss():
    clock = FakeClock()
    fold = Fold(clock)
    fold.nudge()
    assert fold.wanted(**IDLE) is True
    clock.t += 6.1
    assert fold.wanted(**IDLE) is False
    assert fold.wanted(**dict(IDLE, focused=True)) is True
    fold.dismiss()
    assert fold.wanted(**IDLE) is False
    assert fold.wanted(**dict(IDLE, state="thinking")) is True


def test_a_dismissed_field_stays_folded_while_the_keyboard_is_still_leaving_it():
    fold = Fold(FakeClock())
    assert fold.wanted(**dict(IDLE, focused=True)) is True
    fold.dismiss()
    assert fold.wanted(**dict(IDLE, focused=True)) is False    # Esc was pressed; the focus has not moved yet
    assert fold.wanted(**IDLE) is False
    assert fold.wanted(**dict(IDLE, focused=True)) is True     # asked for again
