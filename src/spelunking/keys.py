"""Key names, combos and typing chunks.

Key names are canonical lower-case strings ("a", "return", "escape", "f5",
"left"). Keycodes are macOS virtual keycodes for the US ANSI layout, which is
what shortcuts are defined against.
"""

from __future__ import annotations

from dataclasses import dataclass

MOD_ALIASES = {
    "cmd": "cmd", "command": "cmd", "super": "cmd", "meta": "cmd", "win": "cmd",
    "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt", "option": "alt", "opt": "alt",
    "shift": "shift",
    "fn": "fn",
}

KEY_ALIASES = {
    "enter": "return", "ret": "return",
    "esc": "escape",
    "backspace": "delete",
    "del": "forwarddelete", "forwarddel": "forwarddelete",
    "spacebar": "space",
    "arrowleft": "left", "arrowright": "right", "arrowup": "up", "arrowdown": "down",
    "pgup": "pageup", "prior": "pageup",
    "pgdn": "pagedown", "pgdown": "pagedown", "next": "pagedown",
    "plus": "=", "+": "=", "equal": "=", "equals": "=",
    "minus": "-", "hyphen": "-",
    "comma": ",", "period": ".", "dot": ".", "slash": "/", "backslash": "\\",
    "semicolon": ";", "quote": "'", "apostrophe": "'", "grave": "`", "backtick": "`",
    "bracketleft": "[", "bracketright": "]",
}

KEYCODES: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26,
    "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
    "return": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43,
    "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50,
    "delete": 51, "escape": 53,
    "f17": 64, "f18": 79, "f19": 80, "f20": 90,
    "f5": 96, "f6": 97, "f7": 98, "f3": 99, "f8": 100, "f9": 101, "f11": 103,
    "f13": 105, "f16": 106, "f14": 107, "f10": 109, "f12": 111, "f15": 113,
    "help": 114, "home": 115, "pageup": 116, "forwarddelete": 117, "f4": 118,
    "end": 119, "f2": 120, "pagedown": 121, "f1": 122,
    "left": 123, "right": 124, "down": 125, "up": 126,
}

# Keycodes of the modifier keys themselves, for the event tap.
MODIFIER_KEYCODES = {55: "cmd", 54: "cmd", 56: "shift", 60: "shift", 58: "alt", 61: "alt",
                     59: "ctrl", 62: "ctrl", 63: "fn"}

_KEY_FOR_CODE = {code: name for name, code in KEYCODES.items()}


@dataclass(frozen=True)
class KeyCombo:
    mods: frozenset[str]
    key: str

    def __str__(self) -> str:
        order = ("ctrl", "alt", "shift", "cmd", "fn")
        return "+".join([m for m in order if m in self.mods] + [self.key])


def _canonical_key(token: str) -> str:
    if token in ("-", "+", "_"):
        return KEY_ALIASES.get(token, token)
    name = token.lower().replace("_", "")
    name = KEY_ALIASES.get(name, name)
    if name not in KEYCODES:
        raise ValueError(f"unknown key: {token!r}")
    return name


def parse_combo(text: str) -> KeyCombo:
    """Parse "cmd+shift+s", "Return", "ctrl+-" and the like."""
    s = (text or "").strip()
    if not s:
        raise ValueError("empty key combo")
    if s == "+":
        tokens = ["+"]
    elif s.endswith("++"):
        tokens = s[:-2].split("+") + ["+"]
    else:
        tokens = s.split("+")
    tokens = [t.strip() for t in tokens]
    if any(t == "" for t in tokens):
        raise ValueError(f"malformed key combo: {text!r}")
    mods = set()
    for token in tokens[:-1]:
        mod = MOD_ALIASES.get(token.lower())
        if mod is None:
            raise ValueError(f"unknown modifier: {token!r}")
        mods.add(mod)
    last = tokens[-1]
    if last.lower() in MOD_ALIASES:
        raise ValueError(f"key combo needs a key, not only modifiers: {text!r}")
    return KeyCombo(frozenset(mods), _canonical_key(last))


def keycode_for(key: str) -> int:
    try:
        return KEYCODES[key]
    except KeyError:
        raise ValueError(f"unknown key: {key!r}") from None


def key_for_keycode(code: int) -> str | None:
    return _KEY_FOR_CODE.get(code)


def chunk_text(text: str, limit: int = 20) -> list[tuple[str, str]]:
    """Split text for typing.

    Returns ("text", s) items, each at most `limit` UTF-16 units and never
    splitting a surrogate pair, with ("key", "return") and ("key", "tab")
    where the text has newlines and tabs. Other control characters are dropped.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    chunks: list[tuple[str, str]] = []
    current: list[str] = []
    units = 0

    def flush() -> None:
        nonlocal units
        if current:
            chunks.append(("text", "".join(current)))
            current.clear()
        units = 0

    for ch in text:
        if ch == "\n":
            flush()
            chunks.append(("key", "return"))
        elif ch == "\t":
            flush()
            chunks.append(("key", "tab"))
        elif ord(ch) < 32 or ord(ch) == 127:
            continue
        else:
            width = 2 if ord(ch) > 0xFFFF else 1
            if units + width > limit:
                flush()
            current.append(ch)
            units += width
    flush()
    return chunks
