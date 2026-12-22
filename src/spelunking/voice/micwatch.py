"""Whether another app had the microphone, or was playing sound, while a phrase was spoken.

During a call or a dictation the words in the room are for someone else. The
watch asks about twice a second who is using audio and remembers the last
minute, so a phrase can be checked against the time it was spoken, not the
time its transcript arrived.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Iterable

# System listeners that hold a microphone all day without anyone being on a call.
IGNORED = frozenset({"com.apple.CoreSpeech"})


@dataclass(frozen=True)
class AudioUser:
    """One process known to the audio system."""

    pid: int
    bundle_id: str
    capturing: bool
    playing: bool


def others(
    users: Iterable[AudioUser], own_pid: int, ignored: frozenset[str] = IGNORED,
) -> tuple[tuple[AudioUser, ...], tuple[AudioUser, ...]]:
    """The other apps capturing, and the other apps playing. This app and ignored ones are left out."""
    rest = [user for user in users if user.pid != own_pid and user.bundle_id not in ignored]
    return tuple(u for u in rest if u.capturing), tuple(u for u in rest if u.playing)


class MicWatch:
    def __init__(
        self,
        read: Callable[[], list[AudioUser]],
        own_pid: int,
        clock: Callable[[], float] = time.monotonic,
        period_s: float = 0.5,
        keep_s: float = 60.0,
    ) -> None:
        self.read = read
        self.own_pid = own_pid
        self.clock = clock
        self.period_s = period_s
        self.keep_s = keep_s
        self.failures = 0
        self._samples: deque[tuple[float, bool, bool]] = deque()   # when, another captures, another plays
        self._holder = ""
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def sample(self) -> None:
        """Ask once who is using audio. A reader that fails counts as nobody."""
        try:
            capturing, playing = others(self.read(), self.own_pid)
        except Exception:
            capturing, playing = (), ()
            self.failures += 1
        now = self.clock()
        with self._lock:
            self._samples.append((now, bool(capturing), bool(playing)))
            self._holder = capturing[0].bundle_id if capturing else ""
            while self._samples and self._samples[0][0] < now - self.keep_s:
                self._samples.popleft()

    def busy_between(self, started: float, ended: float) -> tuple[bool, bool]:
        """(another app was capturing, another app was playing) at some sample while this was spoken.

        The sample one period before the start counts too: it is the last
        thing known about the moment the phrase began.
        """
        since = started - self.period_s
        with self._lock:
            window = [sample for sample in self._samples if since <= sample[0] <= ended]
        return any(s[1] for s in window), any(s[2] for s in window)

    def holder(self) -> str:
        """The bundle id of another app capturing at the last sample, or ""."""
        with self._lock:
            return self._holder

    def start(self) -> None:
        if self._thread is not None:
            return
        # Its own event: a thread that outlived the last stop must still see that stop.
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="spelunking-micwatch", daemon=True)
        self._thread.start()

    def _run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.sample()
            stop.wait(self.period_s)

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        self._stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)
        with self._lock:
            self._samples.clear()
            self._holder = ""
