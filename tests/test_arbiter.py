from spelunking.arbiter import InputArbiter, RawEvent
from spelunking.keys import parse_combo


class Spy:
    def __init__(self):
        self.activity = 0
        self.kills = 0
        self.hotkeys = 0

    def make(self, acting=True, **kw):
        arb = InputArbiter(
            parse_combo("ctrl+alt+space"),
            on_user_activity=lambda: setattr(self, "activity", self.activity + 1),
            on_kill=lambda: setattr(self, "kills", self.kills + 1),
            on_hotkey=lambda: setattr(self, "hotkeys", self.hotkeys + 1),
            **kw,
        )
        arb.set_acting(acting)
        return arb


def key(name, t=0.0, mods=(), synthetic=False):
    return RawEvent("key_down", synthetic, t, key=name, mods=frozenset(mods))


def move(dx, dy, t=0.0, synthetic=False):
    return RawEvent("mouse_move", synthetic, t, dx=dx, dy=dy)


def test_synthetic_events_are_ignored():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("a", synthetic=True))
    arb.feed(move(50, 50, synthetic=True))
    arb.feed(RawEvent("mouse_down", True, 0.0))
    arb.feed(key("escape", 0.0, synthetic=True))
    arb.feed(key("escape", 0.2, synthetic=True))
    assert (spy.activity, spy.kills, spy.hotkeys) == (0, 0, 0)


def test_user_key_while_acting_reports_activity():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("a"))
    arb.feed(RawEvent("mouse_down", False, 0.1))
    arb.feed(RawEvent("scroll", False, 0.2))
    assert spy.activity == 3


def test_no_activity_reported_when_not_acting():
    spy = Spy()
    arb = spy.make(acting=False)
    arb.feed(key("a"))
    arb.feed(move(100, 100))
    arb.feed(RawEvent("mouse_down", False, 0.1))
    assert spy.activity == 0


def test_small_mouse_jitter_ignored_large_move_reported():
    spy = Spy()
    arb = spy.make()
    arb.feed(move(1, 1, t=0.00))
    arb.feed(move(1, 0, t=0.05))
    assert spy.activity == 0
    arb.feed(move(4, 3, t=0.10))
    assert spy.activity == 1


def test_jitter_spread_over_time_never_adds_up():
    spy = Spy()
    arb = spy.make()
    for i in range(20):
        arb.feed(move(1, 1, t=i * 0.5))
    assert spy.activity == 0


def test_double_escape_inside_window_kills():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0))
    arb.feed(key("escape", 0.6))
    assert spy.kills == 1


def test_slow_double_escape_does_not_kill():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0))
    arb.feed(key("escape", 1.4))
    assert spy.kills == 0
    arb.feed(key("escape", 1.9))  # the second press starts a new window
    assert spy.kills == 1


def test_other_key_between_escapes_breaks_the_pair():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0))
    arb.feed(key("a", 0.2))
    arb.feed(key("escape", 0.4))
    assert spy.kills == 0


def test_escape_twice_stops_even_with_a_modifier_held():
    # A modifier can be stuck down, by a finger or by a shortcut of Spelunking's own
    # that was cut short. That must never disarm the one key that stops everything.
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0, mods=("cmd",)))
    arb.feed(key("escape", 0.3, mods=("cmd",)))
    assert spy.kills == 1
    arb.feed(key("escape", 5.0, mods=("shift",)))
    arb.feed(key("escape", 5.4))
    assert spy.kills == 2


def test_the_hotkey_counts_as_taking_over_while_spelunking_works():
    # The bar is about to take the keyboard. Anything Spelunking is typing must stop
    # first, or it would end up in the bar and be read as the user's instruction.
    order = []
    arb = InputArbiter(
        parse_combo("ctrl+alt+space"),
        on_user_activity=lambda: order.append("activity"),
        on_kill=lambda: order.append("kill"),
        on_hotkey=lambda: order.append("hotkey"),
    )
    arb.set_acting(True)
    arb.feed(key("space", 0.0, mods=("ctrl", "alt")))
    assert order == ["activity", "hotkey"]


def test_hotkey_needs_exact_modifiers():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("space", 0.0, mods=("ctrl",)))
    arb.feed(key("space", 0.1, mods=("ctrl", "alt", "shift")))
    assert spy.hotkeys == 0


def test_kill_and_hotkey_work_when_not_acting():
    spy = Spy()
    arb = spy.make(acting=False)
    arb.feed(key("space", 0.0, mods=("ctrl", "alt")))
    arb.feed(key("escape", 1.0))
    arb.feed(key("escape", 1.5))
    assert spy.hotkeys == 1 and spy.kills == 1 and spy.activity == 0


def test_set_hotkey_changes_the_combo():
    spy = Spy()
    arb = spy.make()
    arb.set_hotkey(parse_combo("cmd+shift+k"))
    arb.feed(key("space", 0.0, mods=("ctrl", "alt")))
    arb.feed(key("k", 0.1, mods=("cmd", "shift")))
    assert spy.hotkeys == 1


def repeat(name, t=0.0, mods=()):
    return RawEvent("key_down", False, t, key=name, mods=frozenset(mods), repeat=True)


def test_held_escape_does_not_count_as_a_second_press():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0))
    arb.feed(repeat("escape", 0.45))
    arb.feed(repeat("escape", 0.50))
    assert spy.kills == 0


def test_two_real_escapes_still_kill_after_a_brief_hold():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("escape", 0.0))
    arb.feed(repeat("escape", 0.45))
    arb.feed(key("escape", 0.8))
    assert spy.kills == 1


def test_held_hotkey_fires_once():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("space", 0.0, mods=("ctrl", "alt")))
    arb.feed(repeat("space", 0.45, mods=("ctrl", "alt")))
    arb.feed(repeat("space", 0.50, mods=("ctrl", "alt")))
    assert spy.hotkeys == 1 and spy.activity == 1


def test_held_key_keeps_reporting_activity():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("down", 0.0))
    arb.feed(repeat("down", 0.45))
    arb.feed(repeat("down", 0.50))
    assert spy.activity == 3


def test_fn_flag_never_blocks_the_hotkey_or_the_kill():
    spy = Spy()
    arb = spy.make()
    arb.feed(key("space", 0.0, mods=("ctrl", "alt", "fn")))
    arb.feed(key("escape", 1.0, mods=("fn",)))
    arb.feed(key("escape", 1.3, mods=("fn",)))
    assert spy.hotkeys == 1 and spy.kills == 1
    arb.set_hotkey(parse_combo("fn+ctrl+f5"))
    arb.feed(key("f5", 2.0, mods=("ctrl",)))
    assert spy.hotkeys == 2


def test_the_users_own_mouse_use_during_a_task_is_timed():
    spy = Spy()
    arb = spy.make()
    assert arb.last_pointer_touch is None
    arb.feed(key("a", 1.0))  # typing is not the mouse
    arb.feed(move(50, 50, 2.0, synthetic=True))  # Spelunking's own movement
    arb.feed(RawEvent("mouse_down", True, 2.5))
    arb.feed(move(2, 1, 3.0))  # a nudge too small to count
    assert arb.last_pointer_touch is None
    arb.feed(move(10, 0, 4.0))
    assert arb.last_pointer_touch == 4.0
    arb.feed(RawEvent("mouse_down", False, 5.0))
    assert arb.last_pointer_touch == 5.0


def test_mouse_use_while_spelunking_is_idle_is_not_timed():
    spy = Spy()
    arb = spy.make(acting=False)
    arb.feed(move(40, 0, 1.0))
    arb.feed(RawEvent("mouse_down", False, 2.0))
    assert arb.last_pointer_touch is None


# -- hold a key to talk ----------------------------------------------------------

def held(name, down, t=0.0, synthetic=False):
    return RawEvent("modifier", synthetic, t, key=name, down=down)


def talking(acting=False, key="right_option"):
    spy, said = Spy(), []
    arb = spy.make(acting=acting, on_talk=said.append)
    arb.set_talk_key(key)
    return spy, arb, said


def test_holding_the_talk_key_starts_and_letting_go_ends_a_hold():
    spy, arb, said = talking()
    arb.feed(held("right_option", True, 1.0))
    arb.feed(held("right_option", False, 2.0))
    assert said == ["down", "up"]


def test_another_key_while_holding_is_a_shortcut_not_talk():
    spy, arb, said = talking()
    arb.feed(held("right_option", True, 1.0))
    arb.feed(key("e", 1.2, mods=("alt",)))
    arb.feed(held("right_option", False, 1.4))
    assert said == ["down", "cancel"]


def test_other_modifiers_its_own_events_and_a_switched_off_key_do_nothing():
    spy, arb, said = talking()
    arb.feed(held("left_option", True))
    arb.feed(held("right_option", True, synthetic=True))
    assert said == []
    spy, arb, said = talking(key="off")
    arb.feed(held("right_option", True))
    assert said == []


def test_the_talk_key_is_not_the_user_taking_over_a_task():
    spy, arb, said = talking(acting=True)
    arb.feed(held("right_option", True, 1.0))
    arb.feed(held("right_option", False, 2.0))
    assert said == ["down", "up"] and spy.activity == 0


def test_the_right_hand_modifiers_are_told_apart_from_the_left():
    from spelunking.arbiter import modifier_event

    down = modifier_event(61, 0x80000 | 0x40, False, 1.0)          # right option pressed
    assert (down.kind, down.key, down.down) == ("modifier", "right_option", True)
    up = modifier_event(61, 0x100, False, 2.0)                     # let go
    assert (up.key, up.down) == ("right_option", False)
    assert modifier_event(58, 0x80000 | 0x20, False, 1.0).key == "left_option"
    assert modifier_event(54, 0x100000 | 0x10, False, 1.0).key == "right_command"
    assert modifier_event(62, 0x40000 | 0x2000, False, 1.0).key == "right_control"
    assert modifier_event(56, 0x20000, False, 1.0) is None          # shift is not a talk key
    assert modifier_event(61, 0x40, True, 1.0).synthetic is True
