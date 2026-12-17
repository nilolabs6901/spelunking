import sys
import threading
import time

import pytest

from helpers import FakeClock
from spelunking.voice.micwatch import IGNORED, AudioUser, MicWatch, others

ZOOM = AudioUser(700, "us.zoom.xos", True, True)
MUSIC = AudioUser(701, "com.apple.Music", False, True)
US = AudioUser(42, "org.python.python", True, False)
SIRI = AudioUser(90, "com.apple.CoreSpeech", True, False)


def watch_with(users, clock):
    return MicWatch(lambda: list(users), 42, clock)


def test_others_leaves_out_this_app_and_system_listeners():
    assert others([ZOOM, MUSIC, US, SIRI], own_pid=42) == ((ZOOM,), (ZOOM, MUSIC))
    assert "com.apple.CoreSpeech" in IGNORED


def test_a_phrase_knows_whether_another_app_had_the_microphone_while_it_was_spoken():
    clock, users = FakeClock(), []
    watch = watch_with(users, clock)
    watch.sample()
    clock.t, users[:] = 100.5, [ZOOM]
    watch.sample()
    clock.t, users[:] = 101.0, []
    watch.sample()
    assert watch.busy_between(100.4, 100.6) == (True, True)
    assert watch.busy_between(100.6, 100.9) == (True, True)       # the sample one period back counts
    assert watch.busy_between(101.6, 102.0) == (False, False)
    assert watch.busy_between(99.0, 99.2) == (False, False)


def test_music_alone_is_playing_not_capturing():
    clock = FakeClock()
    watch = watch_with([MUSIC], clock)
    watch.sample()
    assert watch.busy_between(99.9, 100.0) == (False, True) and watch.holder() == ""


def test_holder_names_the_app_capturing_now():
    watch = watch_with([ZOOM, US], FakeClock())
    watch.sample()
    assert watch.holder() == "us.zoom.xos"


def test_a_reader_that_fails_counts_as_nobody_and_is_counted():
    def broken():
        raise OSError("no audio")

    watch = MicWatch(broken, 42, FakeClock())
    watch.sample()
    assert watch.busy_between(99.0, 101.0) == (False, False) and watch.failures == 1


def test_old_samples_are_forgotten():
    clock = FakeClock()
    watch = watch_with([ZOOM], clock)
    for _ in range(200):
        clock.t += 0.5
        watch.sample()
    assert len(watch._samples) <= 121 and watch.busy_between(100.0, 100.4) == (False, False)


def test_the_watch_samples_on_its_own_thread_until_stopped():
    seen = threading.Event()

    def read():
        seen.set()
        return [ZOOM]

    watch = MicWatch(read, 42, period_s=0.02)
    watch.start()
    try:
        assert seen.wait(2.0)
        assert watch._thread.name == "spelunking-micwatch" and watch._thread.daemon
        deadline = time.monotonic() + 2.0
        while not watch.holder() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert watch.holder() == "us.zoom.xos"
    finally:
        watch.stop()
    assert watch._thread is None
    watch.stop()                                                   # stopping twice is fine


@pytest.mark.skipif(sys.platform == "darwin", reason="on a Mac the live test covers it")
def test_the_reader_is_empty_away_from_a_mac():
    from spelunking.mac.micuse import read_users

    assert read_users() == []


def test_a_reader_stuck_past_the_stop_does_not_come_back_to_life():
    stuck, calls = threading.Event(), []

    def read():
        calls.append(threading.current_thread())
        if len(calls) == 1:
            stuck.wait(10)
        return []

    watch = MicWatch(read, 42, period_s=0.01)
    watch.start()
    while not calls:
        time.sleep(0.005)
    watch.stop()                     # gives up on the stuck reader
    watch.start()
    try:
        stuck.set()
        calls[0].join(2)
        assert not calls[0].is_alive()
    finally:
        watch.stop()
