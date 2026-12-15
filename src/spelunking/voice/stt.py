"""On-device speech to text with whisper.cpp."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol

import numpy as np

MODEL_DIR = ".whisper-models"
PREFERRED_MODELS = ("ggml-base.en.bin", "ggml-small.en.bin")


class Transcriber(Protocol):
    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str: ...


def find_model(configured: str | None) -> str | None:
    """The speech model to use: the configured file, else a known model in
    ~/.whisper-models. None when there is none; Spelunking never downloads one."""
    if configured:
        path = Path(configured).expanduser()
        if path.is_file():
            return str(path)
    for name in PREFERRED_MODELS:
        path = Path.home() / MODEL_DIR / name
        if path.is_file():
            return str(path)
    return None


class WhisperCppTranscriber:
    """Loads the model on first use. Safe to call from one worker thread."""

    def __init__(self, model_path: str, threads: int = 4) -> None:
        self.model_path = model_path
        self.threads = threads
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                from pywhispercpp.model import Model

                self._model = Model(
                    self.model_path,
                    n_threads=self.threads,
                    print_realtime=False,
                    print_progress=False,
                    redirect_whispercpp_logs_to=None,
                )

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        self.load()
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate != 16000 and len(samples):
            target = int(len(samples) * 16000 / sample_rate)
            samples = np.interp(
                np.linspace(0, len(samples) - 1, target), np.arange(len(samples)), samples
            ).astype(np.float32)
        with self._lock:
            segments = self._model.transcribe(samples, language="en")
        return " ".join(segment.text.strip() for segment in segments).strip()
