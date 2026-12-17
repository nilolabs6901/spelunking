import dataclasses

import pytest

from spelunking.voice.attention import Scene, Verdict, decide, match_name, reserved_name

IDLE = Scene(mode="name", task_running=False, question=False, awake=False, others_on_mic=False,
             others_playing=False, judge_start_age=None)


def said(text, **changes):
    v = decide(text, dataclasses.replace(IDLE, **changes), "spelunking")
    return (v.action, v.text, v.reason)


@pytest.mark.parametrize("text, rest", [
    ("Spelunking, open Safari.", "open Safari"), ("hey spelunking open safari", "open safari"),
    ("Open Safari, Spelunking.", "Open Safari"), ("Spelunkin open safari", "open safari"),
    ("Spell lunking, open Safari", "open Safari"), ("Spelunking", ""), ("OK Spelunking.", ""),
    ("Hey, Spelunking.", ""),                                                  # Review Focus 1
])
def test_the_name_at_either_end_is_taken_off(text, rest):
    assert match_name(text, "spelunking") == (True, rest)


@pytest.mark.parametrize("text", ["open safari", "I went spelunking last year in Kentucky", "hey", "",
                                  "spelunky scroll down", "speaking of which open safari"])
def test_without_the_name_there_is_no_match(text):
    assert match_name(text, "spelunking")[0] is False


def test_spellings_and_short_names():
    assert match_name("spelunky scroll down", "spelunking", ("spelunky",)) == (True, "scroll down")
    assert match_name("orb open safari", "orb") == (True, "open safari")
    assert match_name("or open safari", "orb")[0] is False
    assert match_name("jarvi open mail", "jarvis") == (True, "open mail")
    assert match_name("jarv open mail", "jarvis")[0] is False


def test_everything_passes_all_as_before():
    assert said("open the report", mode="all") == ("pass", "open the report", "all")
    assert said("Spelunking, open the report", mode="all") == ("pass", "Spelunking, open the report", "all")


def test_name_only():
    assert said("open the report") == ("drop", "", "name_only")
    assert said("Spelunking, open the report.") == ("pass", "open the report", "name")
    assert said("Hey, Spelunking.") == ("wake", "", "name")
    assert said("open the report", awake=True) == ("pass", "open the report", "awake")


def test_stop_and_no_never_need_the_name():
    assert said("stop", task_running=True) == ("pass", "stop", "stop")
    assert said("never mind", question=True) == ("pass", "never mind", "stop")
    assert said("no, don't", question=True) == ("pass", "no, don't", "no")
    assert said("stop") == ("drop", "", "idle_stop")


def test_while_a_question_waits_only_a_no_a_stop_or_the_name_counts():        # Review Focus 2
    for overheard in ("yes", "yeah sure", "sounds good", "open the report instead", "what time is lunch"):
        assert said(overheard, question=True, mode="smart") == ("drop", "", "question")
    assert said("Spelunking, yes", question=True) == ("pass", "yes", "name")


def test_an_early_no_stops_what_the_judge_started():
    assert said("no", mode="smart", task_running=True, judge_start_age=3.0) == ("stop", "", "early_no")
    assert said("no", mode="smart", task_running=True, judge_start_age=6.5) == ("judge", "no", "")
    assert said("no", mode="smart", task_running=True) == ("judge", "no", "")


def test_a_call_or_playback_leaves_only_the_name_stop_and_no():
    assert said("open the report", mode="smart", others_on_mic=True) == ("drop", "", "call")
    assert said("open the report", mode="smart", others_playing=True) == ("drop", "", "playing")
    assert said("Spelunking, open the report", mode="smart", others_on_mic=True) == ("pass", "open the report", "name")
    assert said("stop", mode="smart", others_on_mic=True, task_running=True) == ("pass", "stop", "stop")


def test_smart_sends_what_is_left_to_the_judge():
    assert said("open the report", mode="smart") == ("judge", "open the report", "")


def test_noise_is_dropped_first():
    for noise in ("", "  ", "[BLANK_AUDIO]", "Thank you."):
        assert said(noise, mode="all") == ("drop", "", "empty")


# -- after the review ----------------------------------------------------------

def test_a_stop_or_a_plain_no_is_never_taken_for_a_name_that_sounds_like_it():
    working = dataclasses.replace(IDLE, task_running=True)
    asking = dataclasses.replace(IDLE, question=True)
    assert decide("Halt.", working, "walt") == Verdict("pass", "Halt.", "stop")
    assert decide("Halt.", IDLE, "walt") == Verdict("drop", reason="idle_stop")
    assert decide("Nah.", asking, "noah") == Verdict("pass", "Nah.", "no")
    assert decide("Nah.", IDLE, "noah") == Verdict("drop", reason="name_only")
    assert decide("Walt, halt.", working, "walt") == Verdict("pass", "halt", "name")   # the name still works
    assert decide("Noah.", IDLE, "noah") == Verdict("wake", reason="name")


def test_names_that_stop_answer_or_greet_are_reserved():
    for name in ("no", "stop", "halt", "walt", "noah", "okay", "yes", "hey", "cancel", "never mind", "nevermind"):
        assert reserved_name(name), name
    for name in ("spelunking", "jarvis", "dana", "orb", "marcus", "computer", "hey orb", "priya"):
        assert not reserved_name(name), name


@pytest.mark.parametrize("text", ["Spelunking, Spelunking.", "Hey there, Spelunking.", "Spelunking, hey.",
                                  "Hello, Spelunking!", "spelunking spelunking spelunking"])
def test_the_name_with_nothing_but_a_greeting_is_the_name_alone(text):
    assert match_name(text, "spelunking") == (True, "")
    assert said(text) == ("wake", "", "name")


def test_what_is_asked_keeps_its_words_even_when_they_are_the_name_or_a_greeting():
    assert match_name("Spelunking, what is spelunking?", "spelunking") == (True, "what is spelunking")
    assert match_name("Spelunking, say hello there", "spelunking") == (True, "say hello there")
    assert match_name("Spelunking, yes.", "spelunking") == (True, "yes")


def test_a_sentence_that_only_begins_with_no_does_not_turn_a_question_down():
    for overheard in ("No way, that is amazing.", "No, send it to Marcus instead.", "Nobody told me about lunch."):
        assert said(overheard, question=True) == ("drop", "", "question")


def test_what_is_said_while_the_talk_key_is_held_needs_no_name():
    holding = dataclasses.replace(IDLE, held=True)
    assert decide("Open Safari.", holding, "spelunking") == Verdict("pass", "Open Safari.", "held")
    asking = dataclasses.replace(holding, question=True)
    assert decide("Yes.", asking, "spelunking") == Verdict("pass", "Yes.", "held")
    working = dataclasses.replace(holding, task_running=True)
    assert decide("Stop.", working, "spelunking") == Verdict("pass", "Stop.", "stop")


# -- the conversation window --------------------------------------------------

FOLLOWING = dataclasses.replace(IDLE, following=True)


def test_in_the_window_a_command_needs_no_name():
    assert decide("Now open Safari.", FOLLOWING, "bill") == Verdict("pass", "Now open Safari.", "follow")


def test_in_the_window_an_overheard_yes_still_approves_nothing():
    asking = dataclasses.replace(FOLLOWING, question=True)
    assert decide("Yes.", asking, "bill") == Verdict("drop", reason="question")
    assert decide("No.", asking, "bill") == Verdict("pass", "No.", "no")


def test_in_the_window_speech_during_a_call_is_still_dropped():
    assert decide("Open Safari.", dataclasses.replace(FOLLOWING, others_on_mic=True), "bill").reason == "call"


def test_thats_all_closes_the_window_and_so_does_thanks_with_the_name():
    for said in ("That's all.", "That's it.", "We're done.", "All done."):
        assert decide(said, FOLLOWING, "bill") == Verdict("close", reason="close"), said
    for said in ("Thanks, Bill.", "Thank you, Bill.", "Bill, that's all."):
        assert decide(said, IDLE, "bill") == Verdict("close", reason="close"), said
    # A bare thanks is what the speech model hears in silence, so it is thrown away, not obeyed.
    assert decide("Thanks.", FOLLOWING, "bill") == Verdict("drop", reason="empty")
    assert decide("That's all.", IDLE, "bill") == Verdict("drop", reason="name_only")   # nothing to close
