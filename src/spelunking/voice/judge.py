"""Is a heard phrase a request for this computer?

A judge answers that for speech nobody addressed by name. The rules here are
the judge that is always there: they know the words of working on a computer
and the marks of people talking to each other, and when in doubt they say no.
A missed request costs saying the name once; a wrong yes acts on something
nobody asked for.

The same file holds what is needed to measure any judge on a list of phrases.
"""

from __future__ import annotations

import csv
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Protocol

from .phrases import normalize

APP_FOLDERS = (Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
               Path("/System/Applications/Utilities"), Path.home() / "Applications")
MAX_WORDS = 30
FOLLOW_UP_TO = "open the quarterly report"   # the earlier instruction a measured follow-up is asked with


@dataclass(frozen=True)
class Asked:
    """One phrase and the two facts a judge may use."""

    text: str
    task_running: bool = False
    last_instruction: str = ""
    following: bool = False   # said in the seconds after a command was taken (Keep listening)


class Judge(Protocol):
    name: str

    def is_request(self, asked: Asked) -> bool | None:
        """True: a request for this computer. False: not. None: could not say."""


# Words in front of a request that change nothing: "can you", "please", "okay".
_OPENERS = (
    "can you please", "could you please", "would you please", "will you please", "would you mind",
    "can you", "could you", "would you", "will you", "please", "lets", "just", "okay", "ok", "hey",
    "all right", "alright", "so",
)
# Verbs that only make sense on a computer. On their own they are enough.
_COMPUTER_VERBS = (
    "scroll", "click", "double click", "right click", "minimize", "minimise", "maximize", "maximise",
    "undo", "redo", "paste", "bookmark", "screenshot", "take a screenshot", "full screen", "select all",
)
# Verbs that are enough with the right company, and say other things without it:
# "go back to bed", "refresh my memory", "just google it".
_SEARCH_VERBS = ("search for", "look up", "google")
_RELOAD_VERBS = ("refresh", "reload")
_BARE_OBJECTS = (["it"], ["that"], ["this"], ["them"])
# Verbs that lean to the computer: enough unless the rest points at a person.
_LEANING_VERBS = ("type", "copy", "download", "upload", "rename", "press", "hit", "select", "drag", "highlight")
# Verbs used for everything. They need a computer thing to act on.
_GENERAL_VERBS = (
    "open", "close", "go to", "switch to", "switch", "show", "find", "send", "play", "save", "delete",
    "move", "check", "create", "make", "start", "quit", "launch", "print", "reply to", "reply", "archive",
    "fill in", "fill out", "sort", "add", "put", "read", "empty", "summarize", "write", "hide", "share",
    "forward", "remove", "clear", "edit", "insert", "search", "pull up", "bring up", "turn off", "turn on",
)
# Things that exist only on a computer.
_STRONG_THINGS = (
    "tab", "tabs", "browser", "app", "apps", "application", "website", "webpage", "web page", "url",
    "link", "links", "desktop", "downloads", "spreadsheet", "pdf", "screenshot", "cursor", "toolbar",
    "settings", "preferences", "wifi", "wi fi", "bluetooth", "inbox", "search box", "search bar",
    "search field", "address bar", "menu bar", "dropdown", "checkbox", "popup", "pop up", "dialog", "icon",
    "clipboard", "homepage", "finder",
)
# Things that are usually on a computer when someone says open, save or delete them.
_USUAL_THINGS = (
    "file", "files", "folder", "folders", "email", "emails", "document", "documents", "message", "messages",
    "paragraph", "sentence", "article", "column", "row", "result", "results", "form", "field", "page",
)
# Words with a life outside the computer: a window, the trash, a loading dock, a job
# site. They count only when the phrase points at one in front of the speaker.
_HOMONYMS = ("window", "windows", "screen", "menu", "button", "trash", "calendar", "text", "table", "list",
             "site", "dock", "terminal")
_POINTERS = ("this", "these", "my", "new", "next", "previous", "first", "last", "other")
# App names that are also plain words. "Check the mail" is not about Mail.
_PLAIN_WORD_APPS = frozenset({
    "mail", "notes", "calendar", "messages", "music", "photos", "books", "home", "news", "maps", "pages",
    "numbers", "word", "clock", "weather", "tv", "preview", "contacts", "reminders", "stocks", "shortcuts",
    "tips", "phone", "games", "journal", "passwords", "find my", "chess", "dictionary", "calculator",
    "stickies", "keynote", "teams", "zoom", "slack", "signal", "notion", "arc", "things", "bear",
    "terminal", "console", "podcasts", "translate", "code",
})
# Makers' names in front of an app's name, and endings after it, that nobody says.
_MAKERS = ("google", "microsoft", "adobe", "apple")
_NAME_ENDINGS = ("us", "app")
_KEYS = ("enter", "return", "escape", "space", "tab", "delete", "backspace", "command", "control", "option", "shift")
# Verbs that take "me" without it meaning "bring it to me in person".
_ME_IS_FINE = ("show", "read", "find", "tell")
# Someone else is being talked to, or about.
_OTHER_PEOPLE = frozenset({"you", "your", "yours", "youre", "youll", "youve", "yourself"})
_SUBJECTS = frozenset({
    "i", "im", "ill", "ive", "id", "we", "were", "well", "weve", "he", "hes", "she", "shes", "they",
    "theyre", "theyll", "you", "youre", "youll",
})
# How a request about the screen may begin.
_QUESTION_STARTS = ("what", "whats", "which", "where", "wheres", "how many", "how much", "is", "are", "does", "do")
_LOOKING_BACK = frozenset({"was", "were", "did", "had", "why"})
# People ask each other about these as well: "What's the link to the restaurant?" A
# question about one counts when it points at it, or asks what the computer is doing.
_TALKED_ABOUT = frozenset({"link", "links", "app", "apps", "application", "website", "webpage", "web page"})
_ON_SCREEN = ("open", "running", "in front", "on the screen", "on screen", "on the page")
# Facts about this computer, and facts that are about it only when the phrase says whose.
_COMPUTER_FACTS = ("disk space", "macos", "mac os")
_FACTS_OF_MINE = ("battery", "storage", "memory", "wifi", "wi fi", "bluetooth")
_MINE = ("my", "do i have", "this mac", "this computer", "the mac", "the computer")
_NOT_ASKED_ABOUT = frozenset({"wifi", "wi fi", "bluetooth"})   # "What's the Wi-Fi password?" is for a person
# A phrase that continues the last instruction. Words it may begin with:
_FOLLOW_UP_STARTS = ("okay", "ok", "now", "then", "and", "also", "next", "so", "alright")
# and the few whole phrases that mean "the same again" or "the next one" and nothing else.
_NTH = "first|second|third|fourth|fifth|next|last|other|previous"
_FOLLOW_UP = re.compile(
    rf"^(?:again|once more|one more time|try again|try that again|go back"
    rf"|(?:do )?the (?:{_NTH}) one"
    rf"|do (?:that|it|this)(?: again)?(?: for the (?:{_NTH}) [a-z]+)?"
    rf"|(?:do )?(?:the same|the same thing|same thing)(?: again)?(?: for the (?:{_NTH}) [a-z]+)?"
    rf")(?: too| as well| please)?$"
)

# -- the conversation window. Right after a command was taken, a shorter one makes
# sense: "make it bigger", "the other one". It still has to sound like one.
# Words that take up what just happened and ask for nothing themselves:
_TAKING_UP = _OPENERS + _FOLLOW_UP_STARTS + (
    "great", "good", "perfect", "nice", "cool", "yes", "yeah", "no", "actually", "wait", "sorry",
    "i want you to", "i need you to", "id like you to", "go ahead and",
)
_SMALL_CHANGE = "bigger|smaller|higher|lower|larger|longer|shorter|wider|louder|quieter|faster|slower|darker|lighter|bolder"
_WINDOW_WHOLE = re.compile(
    rf"^(?:(?:a (?:little|bit) )?(?:more|less|{_SMALL_CHANGE})|keep going|carry on|go on|continue|next(?: one)?"
    rf"|(?:do )?the (?:{_NTH}|same) one|(?:the )?one (?:above|below)(?: (?:it|that))?"
    rf"|not (?:that|this) one(?: the .+ one| the one .+)?|(?:what|how) about the (?:{_NTH}) one"
    rf"|what does (?:it|this|that) say|start over|skip (?:it|this|that)(?: one)?)$"
)
# Verbs whose object is words to put down: what follows them is content, whoever it mentions.
_CONTENT_VERBS = ("type", "reply", "rename", "replace", "insert", "search for", "look up")
# Verbs that, with "it" or "that one" right behind them, are said to a screen. "Put it",
# "move it", "take it", "turn it" and "leave it" are said across a room all day.
_IT_VERBS = (
    "open", "close", "save", "delete", "send", "copy", "paste", "click", "click on", "drag", "scroll", "zoom in on",
    "make", "change", "remove", "highlight", "find", "search", "show me", "read", "summarize", "print", "archive",
    "clear", "play", "pause", "undo", "select", "add", "edit", "minimize", "maximize", "bold", "underline",
    "center", "duplicate", "forward", "share", "download", "upload", "refresh", "reload", "skip", "try",
)
_WINDOW_VERBS = _GENERAL_VERBS + ("make", "change", "set", "turn", "pause", "skip", "bold", "underline", "center",
                                  "duplicate", "mute", "unmute", "swap", "use", "pick", "choose")
_THIS_ONE = re.compile(
    rf"^(?:it|that|this|them|those|these)(?: one)?\b|^the (?:{_NTH}|same|other two|ones?|[a-z]+ ones?)\b(?: one)?"
)
# Things a follow-up may name that would be too weak on their own.
_WINDOW_THINGS = (
    "title", "heading", "font", "font size", "color", "colour", "text", "video", "song", "track", "volume", "sound",
    "brightness", "button", "chart", "graph", "image", "picture", "logo", "word", "line", "cell", "comma", "period",
    "background", "margin", "margins", "window", "screen", "menu", "tab", "slide", "slides", "table", "sheet",
    "trash", "calendar", "formula", "total", "bullet", "bullets", "spacing", "reply", "draft", "subject line",
)
# Things people work on, on paper as often as on a screen: "open the report" is for the
# computer, "put the report on my desk" is not, so only these verbs go with them.
_WORK_THINGS = (
    "report", "reports", "invoice", "invoices", "proposal", "contract", "quote", "schedule", "dashboard", "thread",
    "presentation", "deck", "agenda", "resume", "receipt", "order", "chat", "conversation", "post", "photo", "photos",
)
_WORK_VERBS = ("open", "close", "send", "print", "save", "delete", "summarize", "check", "show", "show me", "read",
               "find", "edit", "copy", "share", "forward", "archive", "pull up", "bring up", "go to", "switch to",
               "download", "rename", "search")
_NUMBER_WORDS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve fifteen twenty fifty hundred thousand".split())

# -- a sentence that ends in the name with no pause before it.
_DETERMINERS = frozenset("the a an my your our his her their its this that these those each every which what whose no "
                         "any some another".split())


def _starts(words: list[str], phrases: Iterable[str]) -> int:
    """How many words the longest of the phrases takes at the start, or 0."""
    best = 0
    for phrase in phrases:
        parts = phrase.split(" ")
        if len(parts) > best and words[:len(parts)] == parts:
            best = len(parts)
    return best


def _has(text: str, phrases: Iterable[str]) -> bool:
    return any(re.search(rf"(?:^| ){re.escape(phrase)}(?: |$)", text) for phrase in phrases)


class RulesJudge:
    """The built-in judge: word lists and a few patterns. Fast, and it never loads anything."""

    name = "rules"

    def __init__(self, app_names: Iterable[str] = ()):
        names = set()
        for raw in app_names:
            words = normalize(raw).split(" ")
            if words == [""]:
                continue
            names.add(" ".join(words))
            # "Google Chrome" is Chrome and "zoom.us" is Zoom to the person talking.
            if len(words) > 1 and words[0] in _MAKERS:
                names.add(" ".join(words[1:]))
            if len(words) > 1 and words[-1] in _NAME_ENDINGS:
                names.add(" ".join(words[:-1]))
        self._apps = tuple(sorted((n for n in names if n not in _PLAIN_WORD_APPS), key=len, reverse=True))
        self._plain_apps = tuple(sorted(n for n in names if n in _PLAIN_WORD_APPS))

    def is_request(self, asked: Asked) -> bool:
        words = normalize(asked.text).split(" ")
        if words == [""] or len(words) > MAX_WORDS:
            return False
        if asked.following and self._continues(words):
            return True
        if asked.last_instruction and self._follows_up(words):
            return True
        said, words = words, self._without_openers(words)
        if not words:
            return False
        if words == ["go", "back"] and "lets" in said:
            return False   # "Let's go back" is for whoever is walking along
        if self._asks_about_the_screen(words):
            return True
        return self._commands(words)

    @staticmethod
    def _without_openers(words: list[str]) -> list[str]:
        while True:
            taken = _starts(words, _OPENERS)
            if not taken:
                return words
            words = words[taken:]

    def _continues(self, words: list[str]) -> bool:
        """Whether this sounds like the next thing to do, said right after a command was taken.

        Looser than a request out of nowhere, because "send it" and "bigger" have
        something to lean on. Not open: the seconds after a command are exactly
        when people turn to each other and talk about what just happened.
        """
        while True:
            if _WINDOW_WHOLE.match(" ".join(words)):
                return True
            taken = _starts(words, _TAKING_UP)
            if not taken:
                break
            words = words[taken:]
            if not words:
                return False
        if self._commands(words) or self._asks_about_the_screen(words):
            return True
        taken = _starts(words, _CONTENT_VERBS)
        if taken:
            return bool(words[taken:]) and words[taken:] not in _BARE_OBJECTS
        if "attached" in words or any(word in _OTHER_PEOPLE or word in _SUBJECTS for word in words):
            return False
        taken = _starts(words, _IT_VERBS)
        if taken and _THIS_ONE.match(" ".join(words[taken:])):
            return True
        taken = _starts(words, _WINDOW_VERBS)
        rest = words[taken:]
        if not taken or not rest or rest[0] == "me" and words[0] not in _ME_IS_FINE:
            return False
        if words[0] == "add" and rest[0] in _NUMBER_WORDS:
            return True
        if self._names_a_thing(rest, after_launch_verb=True) or _has(" ".join(rest), _WINDOW_THINGS):
            return True
        return bool(_starts(words, _WORK_VERBS)) and _has(" ".join(rest), _WORK_THINGS)

    def _names_a_thing(self, words: list[str], after_launch_verb: bool = False) -> bool:
        text = " ".join(words)
        if _has(text, _STRONG_THINGS) or _has(text, self._apps):
            return True
        if re.search(r"\b[a-z0-9]+ (?:com|org|net|io)\b", text):
            return True
        for i, word in enumerate(words):
            if word in _USUAL_THINGS:
                return True
            if word in _HOMONYMS and any(w in _POINTERS for w in words[max(0, i - 3):i]):
                return True
        # "Open Notes", "switch to Mail": a plain-word app counts right after the verb, with no "the".
        if after_launch_verb and _starts(words, self._plain_apps):
            return True
        return False

    def _commands(self, words: list[str]) -> bool:
        if any(word in _OTHER_PEOPLE for word in words):
            return False
        taken = _starts(words, _COMPUTER_VERBS)
        if taken:
            return True
        if words[:2] == ["go", "back"]:
            return len(words) == 2 or self._names_a_thing(words[2:])
        if words[0] == "zoom":
            return words[1:2] in (["in"], ["out"]) or self._names_a_thing(words[1:])
        if words[0] in _RELOAD_VERBS:
            return len(words) == 1 or words[1:] in _BARE_OBJECTS or self._names_a_thing(words[1:])
        if words[0] == "google" and _starts(words, self._apps) > 1:
            return False   # "Google Chrome is slow" is about the app, not a search
        taken = _starts(words, _SEARCH_VERBS)
        if taken:
            return bool(words[taken:]) and words[taken:] not in _BARE_OBJECTS
        taken = _starts(words, _LEANING_VERBS)
        if taken:
            rest = words[taken:]
            if rest[:1] == ["me"]:
                return False
            if words[0] == "press":
                return bool(rest) and (rest[0] in _KEYS or self._names_a_thing(rest))
            if words[0] == "hit":
                return bool(rest) and rest[0] in _KEYS
            if rest in ([], ["that"], ["it"], ["this"]):
                return False
            return True
        taken = _starts(words, _GENERAL_VERBS)
        if not taken:
            return False
        verb, rest = " ".join(words[:taken]), words[taken:]
        if rest[:1] == ["me"] and verb not in _ME_IS_FINE:
            return False
        if "attached" in rest or "attachment" in rest:
            return False
        launch = verb in ("open", "close", "quit", "launch", "switch to", "go to", "start", "hide")
        return self._names_a_thing(rest, after_launch_verb=launch)

    def _asks_about_the_screen(self, words: list[str]) -> bool:
        if not _starts(words, _QUESTION_STARTS):
            return False
        if any(word in _LOOKING_BACK or word in _OTHER_PEOPLE for word in words):
            return False
        text = " ".join(words)
        if _has(text, _COMPUTER_FACTS) or _has(
                text, (t for t in _STRONG_THINGS if t not in _NOT_ASKED_ABOUT and t not in _TALKED_ABOUT)):
            return True
        if _has(text, _TALKED_ABOUT) and _has(text, _ON_SCREEN):
            return True
        if _has(text, _FACTS_OF_MINE) and _has(text, _MINE):
            return True
        for i, word in enumerate(words):
            if word in _USUAL_THINGS or word in _HOMONYMS or word in _TALKED_ABOUT or word == "error":
                if any(w in ("this", "these", "my") for w in words[max(0, i - 3):i]):
                    return True
        return False

    def _follows_up(self, words: list[str]) -> bool:
        """Whether this continues the instruction given just before.

        Being told there was an earlier instruction is not evidence that a
        phrase is for the computer: people keep talking to each other while a
        task runs. So a follow-up is one of a few whole phrases ("again", "the
        other one"), or a command that would count on its own once "now" or
        "then" is taken off the front.
        """
        if any(word in _SUBJECTS or word in _OTHER_PEOPLE for word in words):
            return False
        rest = list(words)
        while True:
            if _FOLLOW_UP.match(" ".join(rest)):
                return True
            if not rest or rest[0] not in _FOLLOW_UP_STARTS:
                break
            rest = rest[1:]
        return len(rest) < len(words) and bool(rest) and self._commands(rest)


def could_be_asked(text: str) -> bool:
    """Whether a phrase, with the name taken off its end, stands as something asked.

    "Scroll down Bill" does. "Did you pay the electric bill" does not: it is a
    question to a person, and "the electric" is a noun waiting for its last word.
    """
    words = normalize(text).split(" ")
    said = RulesJudge._without_openers(words)
    if not said or said == [""] or any(w in _OTHER_PEOPLE or w in _SUBJECTS for w in said):
        return False
    things = _STRONG_THINGS + _USUAL_THINGS + _HOMONYMS + _WINDOW_THINGS
    if said[-1] in _DETERMINERS and said[-1] not in ("this", "that"):
        return False
    if len(said) > 1 and said[-2] in _DETERMINERS and said[-1] not in things:
        return False
    if _starts(said, _COMPUTER_VERBS) or said[:2] == ["go", "back"] or said[0] == "zoom":
        return True
    if _starts(said, _QUESTION_STARTS):
        return not any(w in _LOOKING_BACK for w in said)
    taken = _starts(said, _LEANING_VERBS + _WINDOW_VERBS + _IT_VERBS + _SEARCH_VERBS + ("call", "tell me"))
    return bool(taken) and len(said) > taken


def installed_app_names(folders: Iterable[Path] = APP_FOLDERS) -> tuple[str, ...]:
    """The names of the apps in these folders, lower case, sorted. A missing folder has none."""
    names = set()
    for folder in folders:
        try:
            entries = list(Path(folder).iterdir())
        except OSError:
            continue
        names.update(entry.name[:-4].lower() for entry in entries if entry.name.lower().endswith(".app"))
    return tuple(sorted(name for name in names if name))


def pick_judge(home: Path, app_names: Iterable[str] = ()) -> Judge:
    """The judge to use. The rules, until a model judge exists to be found under home."""
    return RulesJudge(app_names)


@dataclass(frozen=True)
class Row:
    set: str     # "dev" (rules may be tuned on it) or "held" (never looked at while tuning)
    label: str   # "request", "talk" or "video"
    kind: str
    text: str


@dataclass(frozen=True)
class Score:
    requests: int        # requests asked
    taken: int           # of them, taken
    talk_checks: int     # talk phrases asked, each twice
    wrongly_taken: int   # of them, taken
    video: int           # how-to lines asked
    video_taken: int
    ms: float            # milliseconds per phrase


def read_list(path: Path) -> list[Row]:
    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        return [Row(row["set"], row["label"], row["kind"], row["text"]) for row in reader]


def score(judge: Judge, rows: Iterable[Row]) -> Score:
    """Ask the judge every row and count.

    A request is asked once, a follow-up with an earlier instruction. Talk is
    asked twice, once with nothing and once as if it came right after an
    instruction while a task runs: each wrong yes counts. How-to lines are
    counted apart, because words alone cannot tell them from a request.
    """
    requests = taken = talk_checks = wrongly = video = video_taken = asks = 0
    started = time.perf_counter()
    for row in rows:
        if row.label == "request":
            earlier = FOLLOW_UP_TO if row.kind == "followup" else ""
            requests += 1
            asks += 1
            taken += judge.is_request(Asked(row.text, last_instruction=earlier)) is True
        elif row.label == "talk":
            for asked in (Asked(row.text), Asked(row.text, task_running=True, last_instruction=FOLLOW_UP_TO)):
                talk_checks += 1
                asks += 1
                wrongly += judge.is_request(asked) is True
        elif row.label == "video":
            video += 1
            asks += 1
            video_taken += judge.is_request(Asked(row.text)) is True
    ms = (time.perf_counter() - started) * 1000 / asks if asks else 0.0
    return Score(requests, taken, talk_checks, wrongly, video, video_taken, ms)
