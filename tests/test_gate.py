import pytest

from helpers import FakeClock, run
from spelunking.gate import REFUSED_BUSY, REFUSED_DENIED, REFUSED_STALE, REFUSED_STOPPED, Gate, Refused


def make(idle=1.5, max_wait=30.0, fresh=True):
    """A gate on a test clock. By default Claude has already looked at the screen."""
    clock = FakeClock()
    gate = Gate(idle_resume_s=idle, max_wait_s=max_wait, clock=clock, sleep=clock.sleep)
    if fresh:
        gate.mark_fresh()
    return gate, clock


def test_a_new_gate_refuses_actions_until_the_screen_has_been_seen():
    gate, _ = make(fresh=False)
    assert gate.stale
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STALE
    run(gate.checkpoint(action=False))  # looking is always allowed
    gate.mark_fresh()
    run(gate.checkpoint(action=True))


def test_mark_stale_voids_the_view_and_a_capture_already_under_way():
    gate, _ = make()
    seen = gate.activity_count  # a screenshot starts here
    gate.mark_stale()  # a new instruction arrives while it is being taken
    assert gate.stale and not gate.paused
    gate.mark_fresh(seen)
    assert gate.stale
    gate.mark_fresh(gate.activity_count)
    assert not gate.stale


def test_clean_gate_lets_actions_through():
    gate, clock = make()
    run(gate.checkpoint(action=True))
    run(gate.checkpoint(action=False))
    assert clock.sleeps == 0


def test_killed_refuses_everything():
    gate, _ = make()
    gate.kill()
    for action in (True, False):
        with pytest.raises(Refused) as err:
            run(gate.checkpoint(action=action))
        assert err.value.reason == REFUSED_STOPPED
    assert gate.killed


def test_user_activity_marks_stale_and_refuses_actions():
    gate, clock = make()
    gate.user_active()
    clock.t += 5.0
    assert gate.stale and not gate.paused
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STALE
    assert "new screenshot" in REFUSED_STALE


def test_screenshot_passes_while_stale_and_mark_fresh_clears():
    gate, clock = make()
    gate.user_active()
    clock.t += 5.0
    run(gate.checkpoint(action=False))
    gate.mark_fresh()
    assert not gate.stale
    run(gate.checkpoint(action=True))


def test_checkpoint_waits_for_idle_before_deciding():
    gate, clock = make(idle=1.5)
    start = clock.t
    gate.user_active()
    assert gate.paused
    run(gate.checkpoint(action=False))
    assert clock.t - start >= 1.5
    assert not gate.paused


def test_new_activity_while_waiting_extends_the_wait():
    gate, clock = make(idle=1.0)
    start = clock.t
    gate.user_active()

    def nudge(c):
        if c.sleeps == 10:  # 0.5 s in
            gate.user_active()

    clock.on_sleep = nudge
    run(gate.checkpoint(action=False))
    assert clock.t - start >= 1.5


def test_hold_blocks_until_released():
    gate, clock = make()
    gate.hold("bar")
    assert gate.paused

    def release(c):
        if c.sleeps == 3:
            gate.release("bar")

    clock.on_sleep = release
    run(gate.checkpoint(action=False))
    assert clock.sleeps == 3 and not gate.paused


def test_a_hold_makes_the_view_stale_and_voids_a_capture_under_way():
    # While the bar or a dialog of Spelunking's has the keyboard, the app being
    # worked in has lost it. Whatever Claude saw before no longer holds.
    gate, _ = make()
    seen = gate.activity_count
    gate.hold("bar")
    gate.mark_fresh(seen)
    gate.release("bar")
    assert gate.stale
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STALE


def test_still_in_control_after_max_wait():
    gate, clock = make(idle=1.5, max_wait=4.0)
    gate.user_active()
    clock.on_sleep = lambda c: gate.user_active()
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_BUSY


def test_kill_while_waiting_refuses_at_once():
    gate, clock = make()
    gate.hold("bar")

    def kill(c):
        if c.sleeps == 2:
            gate.kill()

    clock.on_sleep = kill
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STOPPED and clock.sleeps == 2


def test_reset_clears_kill_keeps_holds_and_leaves_the_view_stale():
    gate, clock = make()
    seen = gate.activity_count
    gate.kill()
    gate.hold("bar")
    gate.reset()
    assert not gate.killed
    assert gate.paused  # the bar still has focus; its owner releases it
    gate.release("bar")
    assert not gate.paused
    # What Claude saw before the stop is no longer a basis for acting.
    gate.mark_fresh(seen)
    assert gate.stale
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STALE


def test_mark_fresh_with_stale_token_keeps_stale():
    gate, clock = make()
    seen = gate.activity_count
    gate.user_active()  # the user moved after the view was requested
    gate.mark_fresh(seen)
    assert gate.stale


def test_mark_fresh_with_current_token_clears_stale():
    gate, clock = make()
    gate.user_active()
    seen = gate.activity_count
    gate.mark_fresh(seen)
    assert not gate.stale


def test_a_denial_refuses_actions_but_not_looking_and_is_cleared_on_request():
    gate = Gate()
    gate.mark_fresh()
    gate.deny()
    assert gate.denied
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_DENIED
    run(gate.checkpoint(action=False))
    gate.reset()
    assert gate.denied
    gate.clear_denial()
    gate.mark_fresh()
    run(gate.checkpoint(action=True))


def test_a_denial_is_reported_once_the_pause_is_over_and_before_a_stale_view():
    gate, clock = make(fresh=False)
    gate.deny()
    gate.user_active()
    began = clock.t
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_DENIED and clock.t - began >= 1.5


def test_a_stop_is_reported_before_a_denial():
    gate, _ = make()
    gate.deny()
    gate.kill()
    with pytest.raises(Refused) as err:
        run(gate.checkpoint(action=True))
    assert err.value.reason == REFUSED_STOPPED
