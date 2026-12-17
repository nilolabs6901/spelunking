"""Text handling for spoken input: noise filtering, stop words, yes and no."""

from __future__ import annotations

import re

# Tags a speech model emits for non-speech: [BLANK_AUDIO], (music), [ Silence ].
_NOISE_TAG = re.compile(r"[\[\(][^\]\)]{0,40}[\]\)]|\*[^*]{0,40}\*")
# Phrases whisper tends to invent from silence. None of them is an instruction.
_PHANTOMS = {
    "you", "thank you", "thanks", "thanks for watching", "thank you for watching",
    "bye", "bye bye", "so", "okay", "uh", "um", "hmm",
}
STOP_PHRASES = {
    "stop", "stop it", "stop now", "stop everything", "stop that", "halt", "abort",
    "cancel", "cancel that", "never mind", "nevermind",
    "spelunking stop", "stop spelunking",
}
# Every phrase here is a plain yes. A reply approves only when it is made of
# nothing else, so "ok, but not to Bob" is not an approval.
_YES = {
    "yes", "yeah", "yep", "yup", "sure", "sure thing", "ok", "okay", "go ahead", "go right ahead",
    "go for it", "do it", "approve", "approved", "confirm", "confirmed", "go", "send it",
    "please do", "affirmative", "thats fine", "that is fine", "sounds good", "looks good",
    "of course", "absolutely", "definitely", "correct", "thats right", "thats correct",
}
_POLITE = {"please", "thanks", "thank you"}
_MAX_APPROVAL_WORDS = 8
# Every phrase here is a plain no. A reply is a plain no when it is made of
# these and nothing that asks for something else, so "no, send it to Bob" is not.
_NO = {
    "no", "nope", "nah", "dont", "do not", "cancel", "cancel that", "cancel it", "deny", "denied",
    "no thanks", "no thank you", "dont do it", "do not do it", "negative", "never mind", "nevermind",
    "not yet", "not now", "not right now", "wait", "hold on",
    "leave it", "leave it alone", "leave it be", "leave it as it is", "leave that",
}
_LONGEST_NO = max(len(phrase.split(" ")) for phrase in _NO)
# Everything that stops a task or answers a question. A name the microphone
# answers to must not be one of these, or sound like one.
COMMAND_PHRASES = frozenset(STOP_PHRASES | _YES | _NO)
# "Don't send it", "do not delete that": a no to the very thing that was asked about.
_IT = {"it", "that", "this", "them", "those", "these", "anything"}
# Words people put around a no without asking for anything.
_AROUND_NO = _POLITE | {
    "ok", "okay", "oh", "well", "actually", "um", "uh", "hey", "sorry", "just",
    "yet", "now", "right now", "for now",
    "a second", "a sec", "a moment", "a minute", "one second", "one sec", "one moment",
}
_MAX_REFUSAL_WORDS = 10
_NO_STARTS = {"no", "nope", "nah", "dont", "cancel"}
# Words people put around "stop" without changing what they mean.
_BEFORE_STOP = {"ok", "okay", "please", "no", "wait", "hey", "and", "now", "just"}
_AFTER_STOP = {"please", "now"}


def normalize(text: str | None) -> str:
    """Lower-case, strip punctuation, collapse spaces."""
    text = (text or "").lower().replace("’", "'")
    text = re.sub(r"'", "", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_transcript(text: str | None) -> str:
    """Tidy a transcript. Returns "" when there is nothing worth acting on."""
    text = _NOISE_TAG.sub(" ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not re.search(r"[A-Za-z0-9]", text):
        return ""
    if normalize(text) in _PHANTOMS:
        return ""
    return text


def is_stop_phrase(text: str | None) -> bool:
    norm = normalize(text)
    if norm in STOP_PHRASES:
        return True
    words = norm.split(" ")
    while words and words[0] in _BEFORE_STOP:
        words.pop(0)
    while words and words[-1] in _AFTER_STOP:
        words.pop()
    return " ".join(words) in STOP_PHRASES


def is_plain_no(text: str | None) -> bool:
    """True when the reply is a refusal and nothing more.

    "No, don't send it", "not yet" and "wait" are. "No, send it to Bob" is not:
    it says what to do instead, and that is a new instruction.
    """
    words = normalize(text).split(" ")
    return len(words) <= _MAX_REFUSAL_WORDS and _refuses(words)


def _refuses_the_thing(words: list[str]) -> bool:
    """"dont send it" or "do not send that": a no to what was asked about, and no more."""
    if len(words) == 3:
        return words[0] == "dont" and words[2] in _IT
    return len(words) == 4 and words[:2] == ["do", "not"] and words[3] in _IT


def _refuses(words: list[str], said_no: bool = False) -> bool:
    """True when the words are nothing but refusal phrases, with at least one real no."""
    if not words or words == [""]:
        return said_no
    for size in range(min(_LONGEST_NO, len(words)), 0, -1):
        head, rest = words[:size], words[size:]
        unit = " ".join(head)
        if (unit in _NO or _refuses_the_thing(head)) and _refuses(rest, True):
            return True
        if unit in _AROUND_NO and _refuses(rest, said_no):
            return True
    return False


def _approves(words: list[str], said_yes: bool = False) -> bool:
    """True when the words are nothing but approval phrases, with at least one real yes."""
    if not words:
        return said_yes
    for size in (3, 2, 1):
        if len(words) < size:
            continue
        unit = " ".join(words[:size])
        if unit in _YES and _approves(words[size:], True):
            return True
        if unit in _POLITE and _approves(words[size:], said_yes):
            return True
    return False


def parse_yes_no(text: str | None) -> bool | None:
    """True for an approval, False for a refusal, None for anything else.

    An approval has to be the whole reply. A refusal may be followed by more.
    """
    norm = normalize(text)
    if not norm:
        return None
    if norm in _NO:
        return False
    words = norm.split(" ")
    if len(words) <= _MAX_APPROVAL_WORDS and _approves(words):
        return True
    if words[0] in _NO_STARTS:
        return False
    return None
