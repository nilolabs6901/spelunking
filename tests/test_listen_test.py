import re

from spelunking.config import Config
from spelunking.voice.attention import Heard
from spelunking.voice.judge import RulesJudge
from spelunking.voice.listen_test import run


class BusyWatch:
    def __init__(self, busy):
        self.busy = busy

    def busy_between(self, started, ended):
        return self.busy


def test_a_line_per_phrase_and_nothing_written(tmp_path):
    lines = []
    phrases = [Heard("open the report", 0.0, 1.0), Heard("Spelunking, open the report", 2.0, 3.0),
               Heard("Hey, Spelunking.", 4.0, 5.0), Heard("close it", 6.0, 7.0), Heard("close it", 20.0, 21.0)]
    assert run(Config(voice_addressing="name", keep_listening_s=0), phrases, RulesJudge(), None, lines.append) == 0
    assert lines == ['heard: "open the report"  ->  dropped (name_only)',
                     'heard: "Spelunking, open the report"  ->  taken: "open the report" (name)',
                     'heard: "Hey, Spelunking."  ->  woke (name)',
                     'heard: "close it"  ->  taken: "close it" (awake)',
                     'heard: "close it"  ->  dropped (name_only)']
    assert not (tmp_path / "spelunking-home").exists()


def test_smart_shows_the_judges_answer():
    lines = []
    run(Config(voice_addressing="smart"), [Heard("Scroll down a little.", 0.0, 1.0),
                                           Heard("I'll call you back after lunch.", 2.0, 3.0)],
        RulesJudge(), None, lines.append)
    assert re.fullmatch(r'heard: "Scroll down a little\."  ->  judge yes, taken \(\d+ ms\)', lines[0])
    assert re.fullmatch(r'heard: "I\'ll call you back after lunch\."  ->  judge no, dropped \(\d+ ms\)', lines[1])


def test_the_name_alone_stops_counting_after_eight_seconds():
    lines = []
    run(Config(), [Heard("Spelunking", 0.0, 1.0), Heard("close it", 9.5, 10.5)], RulesJudge(), None, lines.append)
    assert lines == ['heard: "Spelunking"  ->  woke (name)', 'heard: "close it"  ->  dropped (name_only)']


def test_a_follow_up_is_judged_against_what_was_just_taken():
    lines = []
    phrases = [Heard("Now do the same for the second one.", 0.0, 1.0), Heard("Scroll down.", 2.0, 3.0),
               Heard("Now do the same for the second one.", 4.0, 5.0),
               Heard("Now do the same for the third one.", 200.0, 201.0)]
    run(Config(voice_addressing="smart"), phrases, RulesJudge(), None, lines.append)
    assert [" yes" in line for line in lines] == [False, True, True, False]


def test_another_app_on_the_microphone_shows_as_the_reason():
    lines = []
    phrases = [Heard("Scroll down.", 0.0, 1.0), Heard("Spelunking, scroll down", 2.0, 3.0)]
    run(Config(voice_addressing="smart"), phrases, RulesJudge(), BusyWatch((True, False)), lines.append)
    assert lines == ['heard: "Scroll down."  ->  dropped (call)',
                     'heard: "Spelunking, scroll down"  ->  taken: "scroll down" (name)']
    lines.clear()
    run(Config(voice_addressing="smart", voice_quiet_on_calls=False), phrases[:1], RulesJudge(),
        BusyWatch((True, False)), lines.append)
    assert " yes" in lines[0]


def test_everything_takes_it_all_and_noise_is_dropped():
    lines = []
    run(Config(voice_addressing="all"), [Heard("what time is lunch", 0.0, 1.0), Heard("[BLANK_AUDIO]", 2.0, 3.0)],
        RulesJudge(), BusyWatch((True, True)), lines.append)
    assert lines == ['heard: "what time is lunch"  ->  taken: "what time is lunch" (all)',
                     'heard: "[BLANK_AUDIO]"  ->  dropped (empty)']


class FakeMic:
    made = []

    def __init__(self, transcriber, on_heard, on_level=None, on_error=None):
        self.on_heard, self.started, self.stopped = on_heard, False, False
        FakeMic.made.append(self)

    def start(self):
        self.started = True
        self.on_heard(Heard("open the report", 0.0, 1.0))
        self.on_heard(Heard("Spelunking, open the report", 2.0, 3.0))

    def stop(self):
        self.stopped = True


class FakeMicWatch:
    made = []

    def __init__(self, read, own_pid):
        self.started = self.stopped = False
        FakeMicWatch.made.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def busy_between(self, started, ended):
        return (False, False)


def stand_ins(monkeypatch, model="/models/ggml-base.en.bin"):
    import spelunking.voice.listen_test as listen_test
    import spelunking.voice.mic as mic
    import spelunking.voice.micwatch as micwatch
    import spelunking.voice.stt as stt

    FakeMic.made, FakeMicWatch.made = [], []
    monkeypatch.setattr(stt, "find_model", lambda configured: model)
    monkeypatch.setattr(stt, "WhisperCppTranscriber", lambda path: object())
    monkeypatch.setattr(mic, "MicListener", FakeMic)
    monkeypatch.setattr(micwatch, "MicWatch", FakeMicWatch)

    def two_then_ctrl_c(heard):
        yield heard.get(timeout=1)
        yield heard.get(timeout=1)
        raise KeyboardInterrupt

    monkeypatch.setattr(listen_test, "_until_stopped", two_then_ctrl_c)
    return listen_test


def test_main_listens_until_ctrl_c_prints_each_phrase_and_writes_nothing(monkeypatch, capsys, tmp_path):
    listen_test = stand_ins(monkeypatch)
    assert listen_test.main(Config()) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("Listening the way Spelunking would. Answer to: Name only. Name: Spelunking. Judge: rules.")
    assert "Nothing is sent to Claude" in out[0] and out[0].endswith("Press ctrl+C to stop.")
    assert out[1:] == ['heard: "open the report"  ->  dropped (name_only)',
                       'heard: "Spelunking, open the report"  ->  taken: "open the report" (name)']
    (mic,), (watch,) = FakeMic.made, FakeMicWatch.made
    assert mic.started and mic.stopped and watch.started and watch.stopped
    assert not (tmp_path / "spelunking-home").exists()


def test_main_starts_no_watch_when_everything_is_taken(monkeypatch, capsys):
    listen_test = stand_ins(monkeypatch)
    assert listen_test.main(Config(voice_addressing="all")) == 0
    assert FakeMicWatch.made == [] and "Answer to: Everything." in capsys.readouterr().out


def test_main_says_so_when_there_is_no_speech_model(monkeypatch, capsys):
    listen_test = stand_ins(monkeypatch, model=None)
    assert listen_test.main(Config()) == 1
    assert "no whisper.cpp model" in capsys.readouterr().err and FakeMic.made == []


def test_a_long_sentence_begun_within_eight_seconds_of_the_name_counts():
    lines = []
    said = "open the quarterly report and scroll down to the summary at the end"
    run(Config(keep_listening_s=0), [Heard("Spelunking.", 10.0, 11.0), Heard(said, 12.0, 21.5),
                   Heard("Spelunking.", 30.0, 31.0), Heard("close it", 39.5, 40.5)], RulesJudge(), None, lines.append)
    assert lines[1] == f'heard: "{said}"  ->  taken: "{said}" (awake)'
    assert lines[3] == 'heard: "close it"  ->  dropped (name_only)'


def test_it_shows_what_the_conversation_window_would_do():
    lines = []
    run(Config(voice_name="bill"), [Heard("Bill, open the report.", 10.0, 11.0), Heard("Make it bigger.", 14.0, 15.0),
                                    Heard("Did you get lunch yet?", 17.0, 18.0), Heard("That's all.", 20.0, 21.0),
                                    Heard("Make it bigger.", 22.0, 23.0)], RulesJudge(), None, lines.append)
    ends = [line.split("->")[1].split("(")[0].strip() for line in lines]
    assert ends == ['taken: "open the report"', "still listening, judge yes, taken", "still listening, judge no, dropped",
                    "stopped listening", "dropped"]
