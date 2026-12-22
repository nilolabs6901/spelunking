"""`spelunking --listen-test`: hear, and print what would happen to each phrase.

It listens the way the app does and applies the same rules, but nothing is
taken anywhere: no Claude session is started, no log is opened and no file is
written. Each phrase is printed with its verdict, so the person at the Mac can
see how the speech model writes the name and how the rules do in their room.
"""

from __future__ import annotations

import os
import queue
import sys
import time
from typing import Callable, Iterable, Iterator

from ..config import Config, home, spellings
from .attention import AWAKE_S, FOLLOW_LIMIT_S, RECENT_S, Heard, Scene, decide, is_instruction
from .judge import Asked, Judge, installed_app_names, pick_judge

_MODES = {"smart": "Smart", "name": "Name only", "all": "Everything"}


def run(config: Config, phrases: Iterable[Heard], judge: Judge, watch, out: Callable[[str], None]) -> int:
    """Print one line per phrase. `watch` may be None: then no other app is assumed to use audio.

    Nothing is running while it listens, so there is never a task or a question.
    The eight seconds after the name on its own run from the end of that phrase
    to the start of the next one, as in the app. The conversation window (Keep
    listening) opens when something is taken, as if each task were done at once.
    """
    awake_until = follow_until = 0.0
    called_at = float("-inf")
    last: tuple[str, float] | None = None
    for heard in phrases:
        on_mic = playing = False
        if watch is not None and config.voice_addressing != "all":
            capturing, sounding = watch.busy_between(heard.started, heard.ended)
            on_mic = capturing and config.voice_quiet_on_calls
            playing = sounding and config.voice_quiet_when_playing
        scene = Scene(mode=config.voice_addressing, task_running=False, question=False,
                      awake=heard.started < awake_until, others_on_mic=on_mic, others_playing=playing,
                      judge_start_age=None, following=heard.started < follow_until)
        verdict = decide(heard.text, scene, config.voice_name, spellings(config))
        said = f'heard: "{heard.text}"  ->  '
        if verdict.action == "wake":
            awake_until = heard.ended + AWAKE_S
            out(said + "woke (name)")
        elif verdict.action == "pass":
            awake_until = 0.0
            if verdict.reason in ("name", "awake", "held"):
                called_at, follow_until = heard.ended, heard.ended + config.keep_listening_s
            if is_instruction(verdict.text):
                last = (verdict.text, heard.ended)
            out(said + f'taken: "{verdict.text}" ({verdict.reason})')
        elif verdict.action == "judge":
            earlier = last[0] if last is not None and heard.ended - last[1] < RECENT_S else ""
            started = time.perf_counter()
            following = verdict.reason == "follow"
            answer = judge.is_request(Asked(verdict.text, False, earlier, following))
            took_ms = int((time.perf_counter() - started) * 1000)
            kind = "still listening, " if following else ""
            if answer is True:
                last = (verdict.text, heard.ended)
                if following and heard.ended - called_at < FOLLOW_LIMIT_S:
                    follow_until = heard.ended + config.keep_listening_s
                out(said + f"{kind}judge yes, taken ({took_ms} ms)")
            else:
                out(said + f"{kind}judge no, dropped ({took_ms} ms)")
        elif verdict.action == "close":
            follow_until = 0.0
            out(said + "stopped listening (close)")
        else:
            out(said + f"dropped ({verdict.reason})")
    return 0


def _until_stopped(heard: "queue.Queue[Heard]") -> Iterator[Heard]:
    """Phrases as they arrive, for as long as the program runs. ctrl+C ends it."""
    while True:
        try:
            yield heard.get(timeout=0.2)
        except queue.Empty:
            continue


def main(config: Config) -> int:
    from ..mac.micuse import read_users
    from .mic import MicListener
    from .micwatch import MicWatch
    from .stt import WhisperCppTranscriber, find_model

    model = find_model(config.whisper_model)
    if model is None:
        print("spelunking: no whisper.cpp model was found in ~/.whisper-models", file=sys.stderr)
        return 1
    judge = pick_judge(home(), installed_app_names())
    heard: "queue.Queue[Heard]" = queue.Queue()
    watch = None
    if config.voice_addressing != "all" and (config.voice_quiet_on_calls or config.voice_quiet_when_playing):
        watch = MicWatch(read_users, os.getpid())
    mic = MicListener(WhisperCppTranscriber(model), on_heard=heard.put,
                      on_error=lambda message: print(message, file=sys.stderr))
    print(f'Listening the way Spelunking would. Answer to: {_MODES.get(config.voice_addressing, "Name only")}. '
          f"Name: {config.voice_name.capitalize()}. Judge: {judge.name}. Nothing is sent to Claude and "
          "nothing is written down. Press ctrl+C to stop.", flush=True)
    try:
        if watch is not None:
            watch.start()
        mic.start()
        return run(config, _until_stopped(heard), judge, watch, lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        return 0
    finally:
        mic.stop()
        if watch is not None:
            watch.stop()
