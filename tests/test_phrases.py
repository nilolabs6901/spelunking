from spelunking.voice.phrases import clean_transcript, is_plain_no, is_stop_phrase, parse_yes_no


def test_clean_transcript_drops_noise_tags():
    assert clean_transcript("[BLANK_AUDIO]") == ""
    assert clean_transcript("(keyboard clicking)") == ""
    assert clean_transcript(" [ Silence ] ") == ""
    assert clean_transcript(" open  Safari. ") == "open Safari."
    assert clean_transcript("[MUSIC] open Safari (door closes)") == "open Safari"


def test_clean_transcript_drops_punctuation_only_and_none():
    assert clean_transcript("...") == ""
    assert clean_transcript(" . ") == ""
    assert clean_transcript(None) == ""


def test_clean_transcript_drops_whisper_silence_hallucinations():
    for phantom in ("Thank you.", "you", "Thanks for watching!", " Bye. "):
        assert clean_transcript(phantom) == ""
    assert clean_transcript("thank you for the report, now close it") != ""


def test_stop_phrases():
    for phrase in ("Stop.", "stop it", "Spelunking, stop!", "STOP", "cancel", "Halt."):
        assert is_stop_phrase(phrase), phrase
    for phrase in ("stop the video at 2:00", "don't stop", "cancel my 3pm meeting", ""):
        assert not is_stop_phrase(phrase), phrase


def test_parse_yes_no():
    for phrase in ("yes", "Yes.", "go ahead", "do it", "yeah go ahead", "OK", "approve"):
        assert parse_yes_no(phrase) is True, phrase
    for phrase in ("no", "No!", "don't", "cancel", "nope not that", "do not"):
        assert parse_yes_no(phrase) is False, phrase
    for phrase in ("maybe later", "open Notes instead", "", "stop"):
        assert parse_yes_no(phrase) is None, phrase


def test_a_reply_that_only_starts_with_yes_is_not_an_approval():
    for phrase in ("ok don't send it yet", "okay stop", "OK wait", "sure, but not to Bob",
                   "yes but change the subject first", "ok change the recipient to Sarah",
                   "yeah I'll call you back", "yes no", "ok no", "send it to Bob", "please do not"):
        assert parse_yes_no(phrase) is not True, phrase


def test_an_approval_is_the_whole_reply():
    for phrase in ("yes please", "Yes, send it.", "ok go ahead", "sure, go ahead", "please do it",
                   "sounds good, thanks", "yep do it", "Sure thing."):
        assert parse_yes_no(phrase) is True, phrase
    for phrase in ("please", "thanks", "thank you", "please thanks"):
        assert parse_yes_no(phrase) is None, phrase


def test_stop_is_heard_behind_a_filler_word():
    for phrase in ("okay stop", "OK, stop.", "please stop", "stop please", "no stop", "wait, stop",
                   "ok please stop now"):
        assert is_stop_phrase(phrase), phrase
    for phrase in ("don't stop", "stop sign", "ok", "please", "no", "okay stop the video"):
        assert not is_stop_phrase(phrase), phrase


def test_a_reply_made_of_refusals_and_nothing_else_is_a_plain_no():
    for phrase in ("no", "No.", "No!", "no thanks", "no thank you", "nope", "cancel", "never mind",
                   "no no", "No, no.", "no don't", "please don't", "No, don't send it.", "don't send it",
                   "do not send that", "don't do that", "not yet", "nope, not yet", "not now",
                   "no, not right now", "no, leave it", "no leave it as it is", "wait", "hold on",
                   "wait a second", "hold on a sec", "cancel it", "no cancel that",
                   "ok don't send it yet", "ok no"):
        assert is_plain_no(phrase), phrase


def test_a_refusal_that_says_what_to_do_instead_is_not_a_plain_no():
    for phrase in ("no, send it to Bob instead", "don't send it to Bob", "no, change the subject first",
                   "not yet, fix the typo", "wait for the page to load", "wait until five",
                   "hold on to the draft", "don't forget the attachment", "cancel my 3pm meeting",
                   "leave it open and save a copy", "nope not that", "don't cc Bob", "do not reply all",
                   "don't use Chrome"):
        assert not is_plain_no(phrase), phrase


def test_a_plain_no_needs_a_no_in_it():
    for phrase in ("", "yes", "ok", "okay", "please", "thanks", "ok now", "a second", "yes no",
                   "stop", "no stop", "send it"):
        assert not is_plain_no(phrase), phrase


def test_a_plain_no_is_never_read_as_a_yes():
    for phrase in ("ok no", "ok don't send it yet", "okay wait", "sure, not yet", "not yet", "hold on"):
        assert parse_yes_no(phrase) is not True, phrase
    for phrase in ("not yet", "wait", "hold on", "don't send it", "No, no."):
        assert parse_yes_no(phrase) is False, phrase


def test_a_long_reply_is_never_a_plain_no():
    # Weighing a reply phrase by phrase is only done for short ones.
    assert is_plain_no("no " * 10) and not is_plain_no("no " * 11)
