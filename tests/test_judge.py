from collections import Counter
from pathlib import Path

from spelunking.voice.judge import Asked, RulesJudge, installed_app_names, pick_judge, read_list, score

LIST = Path(__file__).parent / "data" / "addressing.tsv"
APPS = ("safari", "mail", "slack", "notes", "calendar", "finder", "terminal", "google chrome", "excel")
SHAPE = {("request", "plain"): (40, 20), ("request", "polite"): (14, 7), ("request", "question"): (10, 5),
         ("request", "followup"): (10, 4), ("talk", "room"): (50, 25), ("talk", "phone"): (20, 10),
         ("talk", "self"): (14, 6), ("talk", "dictation"): (10, 5), ("talk", "hard"): (20, 10),
         ("video", "howto"): (14, 6)}


def test_the_list_has_the_agreed_shape():
    rows = read_list(LIST)
    count = Counter((r.set, r.label, r.kind) for r in rows)
    for (label, kind), (dev, held) in SHAPE.items():
        assert (count[("dev", label, kind)], count[("held", label, kind)]) == (dev, held), (label, kind)
    assert len(rows) == 300 == len({r.text.lower() for r in rows})


def test_the_rules_take_plain_requests_and_leave_plain_talk():
    judge = RulesJudge(APPS)
    for text in ("Open Safari and go to the New York Times.", "Scroll down a little.",
                 "Can you close this window?", "Type hello in the search box."):
        assert judge.is_request(Asked(text)) is True, text
    for text in ("Can you grab me a coffee?", "Open the door for the dog.", "I'll call you back after lunch.",
                 "Did you see the email from Dana?", "Yeah, that works for me."):
        assert judge.is_request(Asked(text)) is False, text


def test_a_follow_up_counts_only_right_after_an_instruction():
    judge, text = RulesJudge(APPS), "Now do the same for the second one."
    assert judge.is_request(Asked(text, last_instruction="rename the first file")) is True
    assert judge.is_request(Asked(text)) is False


def test_the_rules_clear_the_bar_on_rows_they_were_not_tuned_on():
    s = score(RulesJudge(APPS), [r for r in read_list(LIST) if r.set == "held"])
    assert s.talk_checks == 112 and s.requests == 36 and s.video == 6
    assert s.wrongly_taken <= 0.02 * s.talk_checks
    assert s.taken >= 0.5 * s.requests


def test_installed_app_names_reads_app_folders(tmp_path):
    (tmp_path / "Safari.app").mkdir()
    (tmp_path / "Visual Studio Code.app").mkdir()
    (tmp_path / "notes.txt").write_text("")
    assert installed_app_names([tmp_path, tmp_path / "missing"]) == ("safari", "visual studio code")


def test_pick_judge_is_the_rules_while_no_model_is_installed(tmp_path):
    assert pick_judge(tmp_path, APPS).name == "rules"


# -- after the review: follow-ups, words with a life outside the computer, and the dev numbers --

EARLIER = "open the quarterly report"


def after(text, judge=None):
    return (judge or RulesJudge(APPS)).is_request(Asked(text, True, EARLIER))


def test_after_an_instruction_ordinary_remarks_are_still_not_requests():
    # For two minutes after an instruction the judge is told what it was. A short
    # remark in the room must not ride on that.
    for text in ("One second.", "Same here.", "And put the kettle on.", "One moment.", "Last night was fun.",
                 "Then add the eggs.", "Now go to bed.", "Okay, start the car.", "And close the door.",
                 "First things first.", "Next time, maybe.", "Then send it to her.", "Okay.", "Now what?",
                 "And then he left.", "Also the milk.", "Second thoughts?", "Other than that, fine.",
                 "Last one, I promise.", "Next one is on me."):
        assert after(text) is False, text


def test_a_follow_up_is_a_known_whole_phrase_or_a_command_that_would_count_anyway():
    for text in ("Again.", "Do that again.", "Try again.", "Now go back.", "The other one.",
                 "And the next one too.", "Now do the same for the second one.", "Also do the third one.",
                 "Same thing for the last file.", "Now scroll down a bit more.", "Then close this window.",
                 "Okay, now do it again."):
        assert after(text) is True, text
    for text in ("Again.", "The other one.", "Do that again.", "Do the same for the second one."):
        assert RulesJudge(APPS).is_request(Asked(text)) is False, text


def test_verbs_and_things_with_a_life_outside_the_computer_need_more():
    judge = RulesJudge(APPS)
    for text in ("Go back to bed.", "Go back to the office and grab the keys.", "Just google it.",
                 "Refresh my memory, what did he say?", "Check the site before we deliver.",
                 "Move the truck to dock four.", "What's the Wi-Fi password?", "Is the battery dead?",
                 "How much is this one?", "Zoom call at three.", "Hit the brakes."):
        assert judge.is_request(Asked(text)) is False, text
    for text in ("Go back.", "Go back a page.", "Go back to the previous page.", "Refresh.", "Refresh the page.",
                 "Zoom in.", "Zoom out a little.", "Look up the population of Seattle.", "Is my Wi-Fi connected?",
                 "How much battery do I have left?", "Hit enter.", "Turn off bluetooth."):
        assert judge.is_request(Asked(text)) is True, text


def test_a_window_counts_only_when_it_is_pointed_at():
    judge = RulesJudge(APPS)
    assert judge.is_request(Asked("Close this window.")) is True
    assert judge.is_request(Asked("Close the window, it's freezing in here.")) is False
    assert judge.is_request(Asked("Empty the trash can in the garage.")) is False


def test_me_after_the_verb_means_a_person_except_for_show_and_read():
    judge = RulesJudge(APPS)
    assert judge.is_request(Asked("Show me the downloads folder.")) is True
    assert judge.is_request(Asked("Send me the file.")) is False


def test_a_very_long_phrase_is_never_a_request():
    judge = RulesJudge(APPS)
    assert judge.is_request(Asked("Scroll down " + "and down " * 14)) is True      # 30 words
    assert judge.is_request(Asked("Scroll down " + "and down " * 14 + "again")) is False


def test_apps_are_known_by_the_names_people_say():
    judge = RulesJudge(("google chrome", "microsoft excel", "microsoft word", "zoom.us", "terminal"))
    for text in ("Open Chrome.", "Switch to Excel.", "Open Word.", "Open Zoom.", "Switch to Terminal."):
        assert judge.is_request(Asked(text)) is True, text
    for text in ("Check the terminal for the container.", "A word with you.", "Open the word list."):
        assert judge.is_request(Asked(text)) is False, text


def test_the_utilities_folders_are_listed_too():
    from spelunking.voice.judge import APP_FOLDERS

    assert Path("/System/Applications/Utilities") in APP_FOLDERS and Path("/Applications/Utilities") in APP_FOLDERS


def test_the_rules_keep_their_numbers_on_the_rows_they_are_tuned_on():
    s = score(RulesJudge(APPS), [r for r in read_list(LIST) if r.set == "dev"])
    assert s.talk_checks == 228 and s.requests == 74
    assert s.wrongly_taken == 0
    assert s.taken >= 0.75 * s.requests


# -- after the 0.3.0 review --

def test_asking_a_person_about_a_link_or_an_app_is_not_a_request():
    judge = RulesJudge(APPS)
    for text in ("What's the link to the restaurant?", "Is there an app for that?", "Which website was cheaper?"):
        assert judge.is_request(Asked(text)) is False, text
    for text in ("What is this link?", "Is this website safe?", "Which app is in front?", "What apps are open?",
                 "Which browser tab is playing?"):
        assert judge.is_request(Asked(text)) is True, text


def test_an_app_whose_name_starts_with_google_is_not_a_search():
    judge = RulesJudge(APPS)
    assert judge.is_request(Asked("Google Chrome is so slow today.")) is False
    assert judge.is_request(Asked("Google the weather in Boston.")) is True


def test_an_app_with_a_plain_name_of_two_words_can_be_opened():
    judge = RulesJudge(("find my", "mail"))
    assert judge.is_request(Asked("Open Find My.")) is True
    assert judge.is_request(Asked("Open Mail.")) is True
    assert judge.is_request(Asked("Open find.")) is False


def test_lets_go_back_is_said_to_a_person():
    judge = RulesJudge(APPS)
    for earlier in ("", EARLIER):
        assert judge.is_request(Asked("Let's go back.", last_instruction=earlier)) is False
    for text in ("Go back.", "Please go back.", "Let's go back to the previous page."):
        assert judge.is_request(Asked(text)) is True, text


# -- the conversation window --

def in_window(text, judge=None, last="open the quarterly report"):
    return (judge or RulesJudge(APPS)).is_request(Asked(text, last_instruction=last, following=True))


def test_in_the_window_short_commands_that_lean_on_the_last_one_count():
    for text in ("Make it bigger.", "No, the other one.", "Delete that one.", "Send it.", "Bigger.", "Keep going.",
                 "Not that one, the one below it.", "I want you to open the spreadsheet.", "Turn the volume down."):
        assert in_window(text) is True, text
        assert RulesJudge(APPS).is_request(Asked(text, last_instruction="x")) is False or "spreadsheet" in text, text


def test_in_the_window_people_talking_to_each_other_do_not_count():
    for text in ("Yeah, I think so too.", "Did you get lunch yet?", "Put it on the counter.", "Close the door, please.",
                 "Okay, sounds good to me.", "Wait, what did he say?", "Turn off the stove.", "Right, exactly."):
        assert in_window(text) is False, text


def test_the_window_keeps_its_numbers_on_the_rows_it_is_tuned_on():
    from pathlib import Path

    from spelunking.voice.judge import read_list

    rows = [r for r in read_list(Path(__file__).parent / "data" / "window.tsv") if r.set == "dev" and r.kind == "window"]
    talk = [r.text for r in rows if r.label == "talk"]
    asked = [r.text for r in rows if r.label == "request"]
    assert sum(in_window(t) for t in talk) == 0
    assert sum(in_window(t) for t in asked) >= 0.85 * len(asked)


def test_in_the_window_the_things_people_work_on_count_and_the_things_in_a_room_do_not():
    for text in ("Close the report.", "Open the invoice.", "Send the proposal to Dana.", "Print the schedule.",
                 "Summarize the thread.", "Check the dashboard."):
        assert in_window(text) is True, text
    for text in ("Close the door.", "Open the garage.", "Send the kids in.", "Check the oven.", "Open the fridge.",
                 "Save me a seat.", "Find the dog.", "Put the report on my desk.", "Leave the invoice by the door.",
                 "Did you send the invoice?", "I'll print the schedule.",
                 "Please find the attached invoice for October."):   # a letter being dictated
        assert in_window(text) is False, text
