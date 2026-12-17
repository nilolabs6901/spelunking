"""Listens to the microphone and reports what was said.

Audio never leaves the process: the callback hands frames to a worker thread,
which cuts phrases and transcribes them on the Mac.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from typing import Callable

import numpy as np

from .attention import Heard
from .stt import Transcriber
from .vad import EnergyVad

SAMPLE_RATE = 16000
SILENT_DB = -120.0
MIN_HELD_S = 0.25   # a hold with less audio than this was a tap of the key: nothing is sent


def level_db(chunk) -> float:
    """How loud a chunk of audio is, in decibels below full scale. Never under -120."""
    samples = np.asarray(chunk, dtype=np.float64).reshape(-1)
    if not len(samples):
        return SILENT_DB
    rms = float(np.sqrt(np.mean(np.square(samples))))
    return max(SILENT_DB, 20.0 * math.log10(rms)) if rms > 0 else SILENT_DB


class MicListener:
    def __init__(
        self,
        transcriber: Transcriber,
        on_heard: Callable[[Heard], None],
        on_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        device=None,
        vad: EnergyVad | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.transcriber = transcriber
        self.on_heard = on_heard
        self.on_level = on_level
        self.on_error = on_error
        self.device = device
        self.clock = clock
        self.vad = vad or EnergyVad(sample_rate=SAMPLE_RATE)
        self._queue: queue.Queue = queue.Queue()
        self._stream = None
        self._worker: threading.Thread | None = None
        self._held: list | None = None     # audio while the talk key is down
        self._held_from = 0.0

    @property
    def running(self) -> bool:
        return self._stream is not None

    # -- hold to talk ------------------------------------------------------------
    # The times are read when the key moves, and the commands queue behind the
    # audio already captured, so a hold covers exactly the audio between the two.

    def press(self) -> None:
        self._command(("press", self.clock()))

    def release(self) -> None:
        self._command(("release", self.clock()))

    def cancel(self) -> None:
        self._command(("cancel", 0.0))

    def _command(self, command: tuple) -> None:
        if self._worker is not None and self._worker.is_alive():
            self._queue.put(command)
        else:
            self._handle(command)

    def _handle(self, command: tuple) -> None:
        kind, t = command
        if kind == "press":
            self._held, self._held_from = [], t
            return
        audio, self._held = self._held, None
        self.vad = EnergyVad(sample_rate=SAMPLE_RATE)   # what came before the hold is done with
        if kind != "release" or not audio:
            return
        phrase = np.concatenate(audio)
        if len(phrase) < MIN_HELD_S * SAMPLE_RATE:
            return
        try:
            text = self.transcriber.transcribe(phrase, SAMPLE_RATE)
        except Exception as exc:
            if self.on_error:
                self.on_error(f"Speech recognition failed: {exc}")
            return
        text = (text or "").strip()
        if text:
            self.on_heard(Heard(text, self._held_from, t, held=True))

    def feed(self, chunk) -> None:
        """Process a chunk of audio. Called by the worker thread, and by tests."""
        if self._held is not None:
            self._held.append(np.asarray(chunk, dtype=np.float32).reshape(-1))
            return
        for phrase in self.vad.feed(chunk):
            # When it was spoken is read before the slow part, so it does not
            # drift with how long the speech model takes.
            ended = self.clock()
            started = ended - len(phrase) / SAMPLE_RATE
            try:
                text = self.transcriber.transcribe(phrase, SAMPLE_RATE)
            except Exception as exc:
                if self.on_error:
                    self.on_error(f"Speech recognition failed: {exc}")
                continue
            text = (text or "").strip()
            if text:
                self.on_heard(Heard(text, started, ended))

    def start(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        self.vad = EnergyVad(sample_rate=SAMPLE_RATE)
        self._queue = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="spelunking-mic", daemon=True)
        self._worker.start()
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=480,
            device=self.device, callback=self._on_audio,
        )
        stream.start()
        self._stream = stream

    def _on_audio(self, indata, frames, time_info, status) -> None:
        # Runs on the audio thread: copy, say how loud it was, and get out. The
        # level is reported here so it never waits behind a phrase being transcribed.
        chunk = indata[:, 0].copy()
        if self.on_level:
            self.on_level(level_db(chunk))
        self._queue.put(chunk)

    def _work(self) -> None:
        while True:
            chunk = self._queue.get()
            if chunk is None:
                return
            if isinstance(chunk, tuple):
                self._handle(chunk)
            else:
                self.feed(chunk)

    def stop(self, wait: bool = True) -> None:
        """Close the microphone. What was captured before is still transcribed;
        with wait False nothing waits for that."""
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:
                if self.on_error:
                    self.on_error(f"Could not close the microphone: {exc}")
        self._queue.put(None)
        worker, self._worker = self._worker, None
        if wait and worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2)
