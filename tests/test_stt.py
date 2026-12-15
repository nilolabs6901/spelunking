import numpy as np

from spelunking.voice.mic import MicListener
from spelunking.voice.stt import find_model
from test_vad import silence, tone


def test_find_model_prefers_configured_then_base_then_small(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    models = tmp_path / ".whisper-models"
    models.mkdir()
    (models / "ggml-small.en.bin").write_bytes(b"x")
    assert find_model("") == str(models / "ggml-small.en.bin")
    (models / "ggml-base.en.bin").write_bytes(b"x")
    assert find_model(None) == str(models / "ggml-base.en.bin")
    custom = tmp_path / "custom.bin"
    custom.write_bytes(b"x")
    assert find_model(str(custom)) == str(custom)
    assert find_model(str(tmp_path / "missing.bin")) == str(models / "ggml-base.en.bin")


def test_find_model_none_when_nothing_exists(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert find_model("") is None


class FakeTranscriber:
    def __init__(self, text="open safari", fail=False):
        self.text = text
        self.fail = fail
        self.calls = []

    def transcribe(self, audio, sample_rate):
        self.calls.append((len(audio), sample_rate))
        if self.fail:
            raise RuntimeError("model exploded")
        return self.text


def test_mic_pipeline_transcribes_each_utterance():
    heard = []
    stt = FakeTranscriber()
    mic = MicListener(stt, heard.append)
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.0), tone(0.6), silence(1.2)])
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])
    assert heard == ["open safari", "open safari"]
    assert all(rate == 16000 for _, rate in stt.calls)


def test_mic_pipeline_survives_a_transcriber_failure():
    heard = []
    errors = []
    mic = MicListener(FakeTranscriber(fail=True), heard.append, on_error=errors.append)
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.2)])
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])
    assert heard == [] and len(errors) == 1 and "model exploded" in errors[0]


def test_mic_pipeline_skips_empty_transcripts():
    heard = []
    mic = MicListener(FakeTranscriber(text="   "), heard.append)
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.2)])
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])
    assert heard == []


def test_mic_is_not_running_until_started():
    assert MicListener(FakeTranscriber(), lambda t: None).running is False
