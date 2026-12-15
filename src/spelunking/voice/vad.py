"""Cuts a stream of microphone audio into spoken phrases.

A simple energy detector: a frame counts as speech when it is well above a
running estimate of the room's noise. The estimate drops quickly and rises
slowly, so a steady sound (a fan, a hum) is absorbed into the floor instead of
being treated as endless speech.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

NOISE_RISE_DB_PER_S = 2.0
NOISE_FALL_WEIGHT = 0.3
KEEP_TRAILING_MS = 300


class EnergyVad:
    def __init__(
        self,
        sample_rate: int = 16000,
        frame_ms: int = 30,
        margin_db: float = 12.0,
        floor_db: float = -45.0,
        start_frames: int = 3,
        end_ms: int = 700,
        min_ms: int = 350,
        max_s: float = 20.0,
        preroll_ms: int = 300,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.frame_len = int(sample_rate * frame_ms / 1000)
        self.margin_db = margin_db
        self.floor_db = floor_db
        self.start_frames = start_frames
        self.end_frames = max(1, math.ceil(end_ms / frame_ms))
        self.min_frames = max(1, math.ceil(min_ms / frame_ms))
        self.max_frames = max(1, int(max_s * 1000 / frame_ms))
        self.keep_trailing = max(0, KEEP_TRAILING_MS // frame_ms)
        self._rise = NOISE_RISE_DB_PER_S * frame_ms / 1000
        self._pending = np.zeros(0, dtype=np.float32)
        self._preroll: deque[np.ndarray] = deque(maxlen=max(1, preroll_ms // frame_ms))
        self._noise_db = -60.0
        self._run = 0
        self._in_speech = False
        self._frames: list[np.ndarray] = []
        self._voiced = 0
        self._silence = 0
        self.level_db = -120.0

    def feed(self, samples) -> list[np.ndarray]:
        """Add audio (float32, mono, -1..1). Returns any phrases that just ended."""
        chunk = np.asarray(samples, dtype=np.float32).reshape(-1)
        self._pending = np.concatenate([self._pending, chunk]) if len(self._pending) else chunk
        done: list[np.ndarray] = []
        n = self.frame_len
        offset = 0
        while len(self._pending) - offset >= n:
            segment = self._frame(self._pending[offset:offset + n])
            if segment is not None:
                done.append(segment)
            offset += n
        self._pending = self._pending[offset:].copy()
        return done

    def _frame(self, frame: np.ndarray) -> np.ndarray | None:
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))
        db = 20.0 * math.log10(rms + 1e-10)
        self.level_db = db
        speech = db > max(self.floor_db, self._noise_db + self.margin_db)
        if db < self._noise_db:
            self._noise_db += (db - self._noise_db) * NOISE_FALL_WEIGHT
        else:
            self._noise_db = min(db, self._noise_db + self._rise)

        if not self._in_speech:
            self._preroll.append(frame)
            self._run = self._run + 1 if speech else 0
            if self._run >= self.start_frames:
                self._in_speech = True
                self._frames = list(self._preroll)
                self._voiced = self._run
                self._silence = 0
                self._run = 0
                self._preroll.clear()
            return None

        self._frames.append(frame)
        if speech:
            self._voiced += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence >= self.end_frames:
            return self._finish(trim=self._silence - self.keep_trailing)
        if len(self._frames) >= self.max_frames:
            return self._finish(trim=0)
        return None

    def _finish(self, trim: int) -> np.ndarray | None:
        frames = self._frames[: len(self._frames) - trim] if trim > 0 else self._frames
        voiced = self._voiced
        self._in_speech = False
        self._frames = []
        self._voiced = 0
        self._silence = 0
        if voiced < self.min_frames or not frames:
            return None
        return np.concatenate(frames).astype(np.float32)
