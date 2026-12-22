import numpy as np

from helpers import FakeClock
from spelunking.voice.mic import MicListener, level_db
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
    assert [h.text for h in heard] == ["open safari", "open safari"]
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


def test_the_level_is_reported_when_audio_arrives_not_after_transcription():
    levels = []
    mic = MicListener(FakeTranscriber(), on_heard=lambda h: None, on_level=levels.append)
    mic._on_audio(np.full((480, 1), 0.5, dtype=np.float32), 480, None, None)
    assert len(levels) == 1 and -7.0 < levels[0] < -5.0
    assert mic._queue.qsize() == 1 and mic.transcriber.calls == []
    assert level_db(np.zeros(480, dtype=np.float32)) == -120.0


def test_feeding_audio_no_longer_reports_the_level():
    levels = []
    mic = MicListener(FakeTranscriber(), on_heard=lambda h: None, on_level=levels.append)
    mic.feed(tone(0.2))
    assert levels == []


def test_a_phrase_says_when_it_was_spoken():
    heard, clock = [], FakeClock()
    mic = MicListener(FakeTranscriber(), on_heard=heard.append, clock=clock)
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.0)])
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])
    assert [h.text for h in heard] == ["open safari"]
    assert heard[0].ended == 100.0 and 0.7 < heard[0].ended - heard[0].started < 2.0


def test_when_a_phrase_was_spoken_is_read_before_the_slow_part():
    heard, clock = [], FakeClock()

    class SlowTranscriber(FakeTranscriber):
        def transcribe(self, audio, sample_rate):
            clock.t += 3.0
            return super().transcribe(audio, sample_rate)

    mic = MicListener(SlowTranscriber(), on_heard=heard.append, clock=clock)
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.0)])
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])
    assert [h.ended for h in heard] == [100.0]


def chunks(mic, audio):
    for i in range(0, len(audio), 480):
        mic.feed(audio[i:i + 480])


def test_everything_said_while_the_key_is_held_is_one_phrase_even_with_pauses():
    heard, clock = [], FakeClock()
    transcriber = FakeTranscriber("open safari and then scroll")
    mic = MicListener(transcriber, on_heard=heard.append, clock=clock)
    mic.press()
    chunks(mic, np.concatenate([tone(0.6), silence(1.5), tone(0.6)]))   # a pause that would end a phrase
    assert heard == []
    clock.t += 3.0
    mic.release()
    assert [(h.text, h.held) for h in heard] == [("open safari and then scroll", True)]
    assert len(transcriber.calls) == 1 and heard[0].ended == 103.0


def test_a_tap_of_the_key_or_a_cancelled_hold_sends_nothing():
    heard = []
    mic = MicListener(FakeTranscriber(), on_heard=heard.append, clock=FakeClock())
    mic.press()
    chunks(mic, tone(0.1))
    mic.release()
    mic.press()
    chunks(mic, tone(1.0))
    mic.cancel()
    assert heard == []


def test_after_a_hold_the_microphone_listens_as_before():
    heard = []
    mic = MicListener(FakeTranscriber(), on_heard=heard.append, clock=FakeClock())
    mic.press()
    chunks(mic, tone(0.8))
    mic.release()
    chunks(mic, np.concatenate([silence(0.5), tone(0.8), silence(1.0)]))
    assert [h.held for h in heard] == [True, False]
