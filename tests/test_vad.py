import numpy as np

from spelunking.voice.vad import EnergyVad

SR = 16000


def silence(seconds, level=0.0005, seed=1):
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(seconds * SR)) * level).astype(np.float32)


def tone(seconds, amplitude=0.1):
    t = np.arange(int(seconds * SR)) / SR
    return (np.sin(2 * np.pi * 440 * t) * amplitude).astype(np.float32)


def feed_all(vad, audio, chunk=480):
    out = []
    for i in range(0, len(audio), chunk):
        out.extend(vad.feed(audio[i:i + chunk]))
    return out


def test_one_burst_gives_one_utterance_with_preroll():
    audio = np.concatenate([silence(1.0), tone(1.0), silence(1.5)])
    segments = feed_all(EnergyVad(), audio)
    assert len(segments) == 1
    seconds = len(segments[0]) / SR
    assert 1.0 <= seconds <= 2.2
    assert segments[0].dtype == np.float32


def test_two_bursts_separated_by_a_second_give_two():
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.0), tone(0.6), silence(1.2)])
    assert len(feed_all(EnergyVad(), audio)) == 2


def test_short_pause_inside_speech_does_not_split():
    audio = np.concatenate([silence(0.5), tone(0.6), silence(0.3), tone(0.6), silence(1.2)])
    assert len(feed_all(EnergyVad(), audio)) == 1


def test_short_click_is_ignored():
    audio = np.concatenate([silence(0.5), tone(0.12), silence(1.5)])
    assert feed_all(EnergyVad(), audio) == []


def test_silence_gives_nothing():
    assert feed_all(EnergyVad(), silence(5.0)) == []


def test_long_speech_is_cut_at_max():
    audio = np.concatenate([silence(0.5), tone(12.0), silence(1.5)])
    segments = feed_all(EnergyVad(max_s=5.0), audio)
    assert len(segments) >= 2
    assert 4.5 <= len(segments[0]) / SR <= 5.5


def test_feed_accepts_arbitrary_chunk_sizes():
    audio = np.concatenate([silence(0.5), tone(0.8), silence(1.0), tone(0.6), silence(1.2)])
    assert len(feed_all(EnergyVad(), audio, chunk=137)) == 2
    assert len(feed_all(EnergyVad(), audio, chunk=5000)) == 2


def test_adapts_to_raised_noise_floor():
    vad = EnergyVad()
    feed_all(vad, silence(15.0, level=0.0316, seed=2))  # about -30 dBFS; may yield one junk segment while adapting
    assert feed_all(vad, silence(10.0, level=0.0316, seed=3)) == []
    # and speech well above the new floor is still caught
    loud = np.concatenate([tone(1.0, amplitude=0.5), silence(1.5, level=0.0316, seed=4)])
    assert len(feed_all(vad, loud)) == 1


def test_level_tracks_the_last_frame():
    vad = EnergyVad()
    feed_all(vad, silence(0.3))
    quiet = vad.level_db
    feed_all(vad, tone(0.3))
    assert vad.level_db > quiet + 20
