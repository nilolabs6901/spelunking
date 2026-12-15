"""Listens to the microphone and reports what was said.

Audio never leaves the process: the callback hands frames to a worker thread,
which cuts phrases and transcribes them on the Mac.
"""

from __future__ import annotations

import queue
import threading
from typing import Callable

from .stt import Transcriber
from .vad import EnergyVad

SAMPLE_RATE = 16000


class MicListener:
    def __init__(
        self,
        transcriber: Transcriber,
        on_text: Callable[[str], None],
        on_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        device=None,
        vad: EnergyVad | None = None,
    ) -> None:
        self.transcriber = transcriber
        self.on_text = on_text
        self.on_level = on_level
        self.on_error = on_error
        self.device = device
        self.vad = vad or EnergyVad(sample_rate=SAMPLE_RATE)
        self._queue: queue.Queue = queue.Queue()
        self._stream = None
        self._worker: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._stream is not None

    def feed(self, chunk) -> None:
        """Process a chunk of audio. Called by the worker thread, and by tests."""
        for phrase in self.vad.feed(chunk):
            try:
                text = self.transcriber.transcribe(phrase, SAMPLE_RATE)
            except Exception as exc:
                if self.on_error:
                    self.on_error(f"Speech recognition failed: {exc}")
                continue
            text = (text or "").strip()
            if text:
                self.on_text(text)
        if self.on_level:
            self.on_level(self.vad.level_db)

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
        # Runs on the audio thread: copy and get out.
        self._queue.put(indata[:, 0].copy())

    def _work(self) -> None:
        while True:
            chunk = self._queue.get()
            if chunk is None:
                return
            self.feed(chunk)

    def stop(self) -> None:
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
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2)
