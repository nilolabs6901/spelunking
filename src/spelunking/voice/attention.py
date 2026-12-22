"""Whether a heard phrase is meant for Spelunking, and what happens to it.

Pure rules, no I/O. The app describes the moment as a `Scene`; `decide` answers
with a `Verdict`. Only what the rules cannot settle goes on to a judge, and a
judge never gets to approve anything: while a question waits, the rules alone
decide.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .judge import could_be_asked
from .phrases import COMMAND_PHRASES, clean_transcript, is_plain_no, is_stop_phrase, normalize, parse_yes_no

EARLY_NO_S = 6.0   # after the judge started a task, how long a plain no stops it
AWAKE_S = 8.0      # after the name on its own, how long the next phrase counts as meant for it
RECENT_S = 120.0   # how long the last instruction is told to the judge
FOLLOW_LIMIT_S = 180.0   # how long after the name the conversation window may go on renewing itself
MAX_ANSWER_WORDS = 8     # an answer to what it asked is short; anything longer is weighed like the rest
_GREETINGS = frozenset({"hey", "ok", "okay", "hi", "hello", "yo"})
# Said to get attention. Beside the name they ask for nothing: "hey there" is not an instruction.
_CALLING = frozenset({"hey", "hi", "hello", "yo", "there"})
_EDGE_PUNCTUATION = " ,.;:!?-"
# Right after the name with no pause, these tell something about someone: "Bill called me".
_ABOUT_SOMEONE = frozenset({
    "is", "was", "has", "had", "said", "says", "called", "and", "or", "of", "from", "wants", "wanted", "told", "asked",
    "got", "gave", "sent", "needs", "needed", "thinks", "thought", "just", "isnt", "wasnt", "hasnt", "wont", "came",
    "comes", "went", "goes", "does", "doesnt", "didnt", "knows", "knew", "at", "loves", "likes", "liked", "made",
    "makes", "took", "works", "worked", "looks", "looked", "left", "also", "never", "always",
})
_MAY_ASK = frozenset({"will", "would", "can", "could", "should", "did", "do"})   # "Bill can you" asks, "Bill can come" tells
# A sentence that starts like this and runs into the name tells something: "I love spelunking".
_TELLING = frozenset({
    "i", "im", "ive", "ill", "id", "we", "were", "weve", "well", "he", "hes", "she", "shes", "they", "theyre", "its",
    "it", "thats", "the", "a", "an", "my", "our", "his", "her", "their", "you", "youre", "did", "was", "whos",
})
# Names that are everyday words too. Ending a sentence, one of these is more often the word
# than a call, so what comes before it has to stand as something asked.
EVERYDAY_NAMES = frozenset("""
    bill mark rose grace art faith hope jack frank rich chase hunter sky rob pat sue may june april august dawn joy
    penny ruby crystal amber iris daisy violet lily olive basil ginger pepper sage miles grant drew gene ray dot don
    lance dean earl duke king max ace buddy computer friday echo nova star sunny orb jay robin wade skip chip cliff
    heath reed glen stone carol eve harmony melody angel destiny summer autumn winter brook nick pierce trip chuck
    josh jimmy barb peg bud guy boss genie house home assistant spelunking
""".split())


@dataclass(frozen=True)
class Heard:
    """One phrase from the microphone, with when it was spoken (monotonic seconds)."""

    text: str
    started: float
    ended: float
    held: bool = False    # said while the talk key was held: meant for Spelunking


@dataclass(frozen=True)
class Scene:
    """What is true at the moment a phrase is weighed."""

    mode: str                       # "smart", "name" or "all"
    task_running: bool              # starting, thinking, acting or paused
    question: bool                  # a question waits for yes or no
    awake: bool                     # the name was just said on its own
    others_on_mic: bool             # another app had the microphone while the phrase was spoken
    others_playing: bool            # this Mac was playing sound while the phrase was spoken
    judge_start_age: float | None   # seconds since the judge started a task that has not clicked or typed yet
    held: bool = False              # said while the talk key was held
    following: bool = False         # begun while the conversation window was open
    answering: bool = False         # and it asked something, right after being called


@dataclass(frozen=True)
class Verdict:
    action: str        # "pass", "wake", "stop", "judge", "close" or "drop"
    text: str = ""     # what goes on, with the name taken off
    reason: str = ""   # a code for the log; never the words


def is_instruction(text: str) -> bool:
    """Whether taken speech is something to do, and not an answer or a stop."""
    return parse_yes_no(text) is None and not is_stop_phrase(text)


def _distance(a: str, b: str) -> int:
    """How many letters must be added, removed or swapped to turn a into b."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _folded(word: str) -> str:
    """A word as it sounds: "Bil" and "Byll" are "bil", and so is "Bill"."""
    word = word.replace("ph", "f").replace("ck", "k").replace("c", "k").replace("y", "i")
    return "".join(ch for i, ch in enumerate(word) if i == 0 or ch != word[i - 1])


def _is_name(word: str, target: str) -> bool:
    """Whether a heard word is the name, as the speech model may have spelled it.

    A short name is one letter from half a dozen everyday words ("bill" from will,
    bell, kill, hill, till and bills), so it has to sound the same. A long one is
    forgiven a letter or two.
    """
    if len(target) < 6:
        return _folded(word) == _folded(target)
    return _close(word, target)


def _close(word: str, target: str) -> bool:
    """Whether two words are a letter or two apart: more is forgiven for a long one."""
    limit = 2 if len(target) >= 7 else 1 if len(target) >= 4 else 0
    if abs(len(word) - len(target)) > limit:
        return False
    return _distance(word, target) <= limit


def reserved_name(name: str) -> bool:
    """Whether a name is, or would be heard as, a word that stops, answers or greets.

    The speech model's spelling of a name is forgiven a letter or two. "Walt"
    is one letter from "halt": with that name a stop could not be told from a
    call, so such a name is refused when it is chosen.
    """
    said = normalize(name)
    target = said.replace(" ", "")
    if not target:
        return False
    return said in _GREETINGS or any(_close(phrase.replace(" ", ""), target) for phrase in COMMAND_PHRASES)


def _calls_only(plain: list[str], named) -> bool:
    """Whether these words are only greetings and the name again: nothing was asked."""
    at = 0
    while at < len(plain):
        if not plain[at] or plain[at] in _CALLING:
            at += 1
            continue
        for count in (1, 2, 3):
            if at + count <= len(plain) and named(plain[at:at + count]):
                at += count
                break
        else:
            return False
    return True


def _rest(words: list[str]) -> str:
    return " ".join(words).strip(_EDGE_PUNCTUATION)


def match_name(text: str, name: str, spellings: Iterable[str] = ()) -> tuple[bool, str]:
    """Whether the phrase starts or ends with the name, and the phrase without it.

    The name may follow one greeting word, and the speech model may have split
    it over up to three words. The rest keeps its own capitals; "" means the
    name was all there was: alone, said twice, or with only a greeting.
    """
    words = (text or "").split()
    plain = [normalize(word).replace(" ", "") for word in words]
    targets = [t for t in (normalize(n).replace(" ", "") for n in (name, *spellings)) if t]
    if not targets or not any(plain):
        return False, ""

    def named(chunk: list[str]) -> bool:
        joined = "".join(chunk)
        return bool(joined) and any(_is_name(joined, target) for target in targets)

    everyday = normalize(name) in EVERYDAY_NAMES

    def paused(at: int) -> bool:
        """Whether the speech model heard a pause after this word."""
        return words[at][-1:] in ",.;:!?-"

    def told_about(after: int) -> bool:
        """The name opens the sentence, and the sentence is about its owner."""
        if after >= len(plain) or paused(after - 1):
            return False
        following = plain[after + 1] if after + 1 < len(plain) else ""
        if plain[after] in _MAY_ASK:
            return following not in ("you", "we", "i")
        return plain[after] in _ABOUT_SOMEONE

    def only_ends_in_it(before: int) -> bool:
        """The name closes the sentence without being called."""
        rest = " ".join(words[:before])
        if not rest or paused(before - 1) or is_stop_phrase(rest) or parse_yes_no(rest) is not None:
            return False
        if _calls_only(plain[:before], named) or _closes(rest):
            return False
        opening = next((p for p in plain if p and p not in _GREETINGS), "")
        return opening in _TELLING or (everyday and not could_be_asked(rest))

    def left(lo: int, hi: int) -> str:
        rest = _rest(words[lo:hi])
        if rest and not is_stop_phrase(rest) and not is_plain_no(rest) and _calls_only(plain[lo:hi], named):
            return ""
        return rest

    start = 0
    while start < len(plain) and not plain[start]:
        start += 1
    after_greeting = start + 1 if plain[start] in _GREETINGS else start
    for begin in dict.fromkeys((start, after_greeting)):
        for count in (1, 2, 3):
            if begin + count > len(plain):
                break
            if named(plain[begin:begin + count]):
                if told_about(begin + count):
                    break     # or "Spelunking is fun" would be the name "spelunkingis"
                return True, left(begin + count, len(words))
    for count in (1, 2, 3):
        if count > len(plain):
            break
        if named(plain[len(plain) - count:]) and not only_ends_in_it(len(plain) - count):
            return True, left(0, len(words) - count)
    return False, ""


# Said to end a conversation window. Never sent on: they would start a task.
_CLOSING = frozenset({"thats all", "thats it", "thanks", "thank you", "thanks thats all", "were done",
                      "done for now", "thats all for now", "all done"})


def _closes(text: str) -> bool:
    return normalize(text).replace("'", "") in _CLOSING


def decide(text: str, scene: Scene, name: str, spellings: Iterable[str] = ()) -> Verdict:
    """What happens to one heard phrase."""
    said = clean_transcript(text)
    if not said:
        return Verdict("drop", reason="empty")
    if scene.mode == "all":
        return Verdict("pass", said, "all")
    # A stop or a plain no is never the name, however close a chosen name comes to one.
    stop, no = is_stop_phrase(said), is_plain_no(said)
    if scene.held and not stop:
        # Holding the key is the clearest way to say "this is for you", so it counts
        # as the name does, a yes to a question included. A stop is still a stop.
        return Verdict("pass", said, "held")
    addressed, rest = (False, "") if stop or no else match_name(said, name, spellings)
    if (addressed and rest and _closes(rest)) or (scene.following and _closes(said)):
        return Verdict("close", reason="close")
    if addressed:
        return Verdict("pass", rest, "name") if rest else Verdict("wake", reason="name")
    if scene.awake:
        return Verdict("pass", said, "awake")
    # From here on nobody said the name. Stopping and saying no stay that easy;
    # everything else has to earn its way.
    if stop:
        if scene.task_running or scene.question:
            return Verdict("pass", said, "stop")
        return Verdict("drop", reason="idle_stop")
    if scene.question:
        # Approving takes a click or the name. An overheard sentence must not
        # turn the question down either: only a plain no does.
        return Verdict("pass", said, "no") if no else Verdict("drop", reason="question")
    if scene.judge_start_age is not None and scene.judge_start_age < EARLY_NO_S and no:
        return Verdict("stop", reason="early_no")
    if scene.others_on_mic:
        return Verdict("drop", reason="call")
    if scene.others_playing:
        return Verdict("drop", reason="playing")
    if scene.following:
        # Just after a command was taken, the next one needs no name, but it has to sound
        # like one: people talk to each other right then too. This comes after the
        # question, so a yes still takes the name, and after the call check.
        if scene.answering and len(said.split()) <= MAX_ANSWER_WORDS:
            return Verdict("pass", said, "answer")
        return Verdict("judge", said, "follow")
    if scene.mode != "smart":
        return Verdict("drop", reason="name_only")
    return Verdict("judge", said)
