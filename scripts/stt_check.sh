#!/bin/sh
# Speech check. Has macOS speak a phrase into a file (nothing is played), runs
# it through the same whisper.cpp model Spelunking uses, and checks the words
# come back. The temporary audio files are deleted afterwards.
#
#   scripts/stt_check.sh
set -eu
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
say -o "$tmp/phrase.aiff" "open the calculator and add two numbers"
afconvert -f WAVE -d LEI16@16000 -c 1 "$tmp/phrase.aiff" "$tmp/phrase.wav"
.venv/bin/python - "$tmp/phrase.wav" <<'PY'
import sys
import wave

import numpy as np

from spelunking.config import Config
from spelunking.voice.phrases import clean_transcript
from spelunking.voice.stt import WhisperCppTranscriber, find_model

model = find_model(Config().whisper_model)
if model is None:
    print("FAIL  no whisper.cpp model found in ~/.whisper-models")
    sys.exit(1)
with wave.open(sys.argv[1], "rb") as f:
    samples = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
text = clean_transcript(WhisperCppTranscriber(model).transcribe(samples))
print(f"model: {model}")
print(f"heard: {text!r}")
ok = "calculator" in text.lower()
print("ok    speech is transcribed on this Mac" if ok else "FAIL  the phrase was not recognized")
sys.exit(0 if ok else 1)
PY
