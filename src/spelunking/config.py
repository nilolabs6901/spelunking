"""Settings, stored as JSON in ~/.spelunking/config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .keys import parse_combo
from .speed import SPEEDS

DEFAULT_HOTKEY = "ctrl+alt+space"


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

    @property
    def model(self) -> str:
        return self.model_smart if self.model_tier == "smart" else self.model_fast


_CHOICES = {
    "model_tier": {"fast", "smart"},
    "effort": {"low", "medium", "high"},
    "mouse_speed": set(SPEEDS),
    "screenshot_format": {"jpeg", "png"},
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
            setattr(cfg, field.name, value)
    return cfg


def save(cfg: Config, path: Path | None = None) -> None:
    path = Path(path) if path else home() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
