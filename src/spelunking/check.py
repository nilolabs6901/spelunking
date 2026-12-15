"""Diagnostics for `spelunking --check`.

Everything here only looks. Nothing prompts, moves the pointer, records the
screen or contacts Claude.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Mapping

from .claude_cli import find_claude
from .config import Config
from .messages import WHERE_TO_GRANT
from .policy import SignInPolicy, required
from .voice.stt import find_model


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    warn: bool = False  # worth knowing, but Spelunking runs without it


def _claude(config: Config, policy: SignInPolicy, environ: Mapping[str, str]) -> list[CheckResult]:
    """Where Claude Code is, then whatever the sign-in policy has to say."""
    path = find_claude(config.claude_path)
    if path:
        results = [CheckResult("Claude Code", True, path)]
    else:
        results = [CheckResult(
            "Claude Code", False, "Not found. Install Claude Code, then set ANTHROPIC_API_KEY. See the README.")]
    results.extend(CheckResult(*line) for line in policy.check(environ, path))
    return results


def _permission(name: str, granted: bool, on: str, off: str) -> CheckResult:
    if granted:
        return CheckResult(name, True, on)
    return CheckResult(name, False, f"Off. {off} Turn it on in {WHERE_TO_GRANT}.")


def _mac(config: Config) -> list[CheckResult]:
    try:
        from .mac import perms
        from .mac.capture import display_geometry
    except ImportError as err:
        return [CheckResult("Mac frameworks", False, f"pyobjc is not installed ({err}). Reinstall Spelunking.")]
    geo = display_geometry(config.screenshot_max_width, config.screenshot_max_pixels)
    results = [
        CheckResult("Display", True,
                    f"{geo.logical_w}x{geo.logical_h}, screenshots at {geo.model_w}x{geo.model_h}."),
        _permission("Accessibility", perms.accessibility_trusted(),
                    "Spelunking can use the mouse and keyboard.",
                    "Spelunking cannot use the mouse or keyboard."),
        _permission("Screen Recording", perms.screen_capture_allowed(),
                    "Spelunking can see the screen.",
                    "Spelunking cannot see the screen."),
    ]
    if perms.input_monitoring_allowed():
        results.append(CheckResult(
            "Watching input", True, "Spelunking notices when you take over, and Esc twice works."))
    elif not perms.accessibility_trusted():
        results.append(CheckResult(
            "Watching input", True, "Comes with Accessibility. Nothing more to turn on.", warn=True))
    else:
        results.append(CheckResult(
            "Watching input", False,
            f"Off. Turn on Input Monitoring in {WHERE_TO_GRANT}, or Spelunking cannot yield to you."))
    if perms.secure_input_on():
        results.append(CheckResult(
            "Secure input", True,
            "On right now: a password field has the keyboard, or the app in front (often the "
            "terminal itself) has Secure Keyboard Entry switched on. While it is on Spelunking "
            "cannot see Esc and will not act.", warn=True))
    else:
        results.append(CheckResult("Secure input", True, "Off. Spelunking can see Esc."))
    try:
        import sounddevice

        device = sounddevice.query_devices(kind="input")
        results.append(CheckResult("Microphone", True, f"{device['name']}."))
    except Exception as err:
        results.append(CheckResult(
            "Microphone", True, f"No input device available ({err}). Voice is unavailable.", warn=True))
    return results


def _speech(config: Config) -> CheckResult:
    model = find_model(config.whisper_model)
    if model:
        return CheckResult("Speech model", True, str(model))
    return CheckResult(
        "Speech model", True,
        "None found in ~/.whisper-models. Voice is unavailable until a whisper.cpp model is there.",
        warn=True)


def run_checks(
    config: Config,
    platform: str | None = None,
    *,
    policy: SignInPolicy,
    environ: Mapping[str, str] | None = None,
) -> list[CheckResult]:
    platform = platform or sys.platform
    results = _claude(config, required(policy), os.environ if environ is None else environ)
    if platform == "darwin":
        results.extend(_mac(config))
    else:
        results.append(CheckResult("macOS", False, f"Spelunking drives a Mac. This machine runs {platform}."))
    results.append(_speech(config))
    return results


def exit_code(results: list[CheckResult]) -> int:
    return 1 if any(not r.ok for r in results) else 0


def format_report(results: list[CheckResult]) -> str:
    width = max((len(r.name) for r in results), default=0)
    lines = []
    for r in results:
        mark = "FAIL" if not r.ok else ("note" if r.warn else "ok")
        lines.append(f"{mark:<5} {r.name:<{width}}  {r.detail}")
    problems = sum(1 for r in results if not r.ok)
    lines.append("")
    if problems:
        lines.append(f"{problems} problem{'' if problems == 1 else 's'} to fix before Spelunking can run.")
    else:
        lines.append("Everything Spelunking needs is ready.")
    return "\n".join(lines)
