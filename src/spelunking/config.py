"""Settings, stored as JSON in ~/.spelunking/config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .keys import parse_combo
from .speed import SPEEDS
from .voice.attention import reserved_name
from .voice.phrases import normalize

DEFAULT_HOTKEY = "ctrl+alt+space"
DEFAULT_NAME = "spelunking"


@dataclass
class Config:
    model_fast: str = "claude-haiku-5-5"
    model_smart: str = "claude-sonnet-5-5"
    model_tier: str = "fast"
    effort: str = "low"
    mouse_speed: str = "normal"
    hotkey: str = DEFAULT_HOTKEY
    custom_instructions: str = ""
    voice_on_start: bool = False
    whisper_model: str = ""
    idle_resume_s: float = 1.5
    esc_window_s: float = 1.0
    screenshot_max_width: int = 1280
    screenshot_max_pixels: int = 1_000_000
    screenshot_format: str = "jpeg"
    jpeg_quality: int = 85
    settle_scale: float = 1.0
    claude_path: str = "auto"
    caption_text_color: str = ""
    caption_background_color: str = ""
    show_usage: bool = True
    orb: bool = True
    orb_motion: str = "full"
    # The orb rests small and grows to its full size while it is in use.
    orb_small_when_idle: bool = True
    # Where the orb was dragged to, per screen: "<screen>=<x share>,<y share>;..." (ui/orb_spot.py).
    orb_spots: str = ""
    # Who the microphone answers to: "smart" (the name, or what a judge takes for a
    # request), "name" (only speech that starts or ends with the name), "all".
    voice_addressing: str = "name"
    voice_name: str = DEFAULT_NAME
    voice_name_spellings: str = ""
    voice_quiet_on_calls: bool = True
    voice_quiet_when_playing: bool = False
    voice_note_seen: bool = False
    # Hold this key, talk, let go: what was said goes to Spelunking without the name.
    talk_key: str = "right_option"
    # After a command is taken, the next one needs no name for this many seconds of quiet.
    # 0 switches it off. The seconds do not run down while a task runs.
    keep_listening_s: int = 20

    @property
    def model(self) -> str:
        return self.model_smart if self.model_tier == "smart" else self.model_fast


_CHOICES = {
    "model_tier": {"fast", "smart"},
    "effort": {"low", "medium", "high"},
    "mouse_speed": set(SPEEDS),
    "screenshot_format": {"jpeg", "png"},
    "orb_motion": {"full", "calm", "still"},
    "voice_addressing": {"smart", "name", "all"},
    "keep_listening_s": {0, 10, 20, 60},
    "talk_key": {"right_option", "left_option", "right_command", "right_control", "off"},
}
_RANGES = {
    "idle_resume_s": (0.2, 30.0),
    "esc_window_s": (0.2, 3.0),
    "screenshot_max_width": (640, 1568),
    "screenshot_max_pixels": (300_000, 1_150_000),
    "jpeg_quality": (30, 95),
    "settle_scale": (0.0, 5.0),
}


def hotkey_error(text: str) -> str | None:
    """Why a hotkey cannot be used, or None when it can."""
    try:
        combo = parse_combo(text)
    except ValueError as err:
        return f"That is not a shortcut ({err})."
    # shift+a is a capital A, and fn is ignored when matching.
    if not combo.mods & {"ctrl", "alt", "cmd"}:
        return "A hotkey needs ctrl, alt or cmd, or it would fire while you type."
    return None


def name_error(text: str) -> str | None:
    """Why a name cannot be what the microphone answers to, or None when it can."""
    name = normalize(text)
    letters = sum(ch.isalpha() for ch in name)
    if any(ch.isdigit() for ch in name):
        return "A name is letters only: the speech model writes digits in too many ways."
    if letters < 2 or len(name) > 24:
        return "A name is 2 to 24 letters."
    if reserved_name(name):
        return "That is, or sounds like, a word that stops, answers or greets. Pick another name."
    return None


def spellings(cfg: "Config") -> tuple[str, ...]:
    """The extra spellings of the name, as the speech model might write them.

    A spelling follows the name's own rules. One that does not is left out: "a"
    would make every sentence that begins with "A" a call.
    """
    parts = (normalize(part) for part in cfg.voice_name_spellings.split(","))
    return tuple(s for s in parts if s and name_error(s) is None)


def _valid(name: str, default, value) -> bool:
    if isinstance(default, bool):
        if not isinstance(value, bool):
            return False
    elif isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            return False
    elif isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
    elif not isinstance(value, str):
        return False
    if name in _CHOICES and value not in _CHOICES[name]:
        return False
    if name in _RANGES:
        low, high = _RANGES[name]
        if not low <= value <= high:
            return False
    if name == "hotkey" and hotkey_error(value):
        return False
    if name in ("model_fast", "model_smart") and not value.strip():
        return False
    if name == "voice_name" and name_error(value):
        return False
    return True


def home() -> Path:
    override = os.environ.get("SPELUNKING_HOME")
    return Path(override) if override else Path.home() / ".spelunking"


def load(path: Path | None = None) -> Config:
    """Read settings. Missing, corrupt or invalid values fall back to defaults."""
    path = Path(path) if path else home() / "config.json"
    cfg = Config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cfg
    if not isinstance(raw, dict):
        return cfg
    for field in fields(Config):
        if field.name in raw and _valid(field.name, getattr(cfg, field.name), raw[field.name]):
            value = raw[field.name]
            if isinstance(getattr(cfg, field.name), float):
                value = float(value)
            if field.name == "voice_name":
                value = normalize(value)
            setattr(cfg, field.name, value)
    return cfg


def save(cfg: Config, path: Path | None = None) -> None:
    path = Path(path) if path else home() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
