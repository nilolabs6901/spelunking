"""Wording shared by the interface, the terminal modes and the diagnostics."""

from __future__ import annotations

_WINDOWS = {
    "five_hour": "the 5-hour limit",
    "seven_day": "the weekly limit",
    "seven_day_opus": "the weekly Opus limit",
    "seven_day_sonnet": "the weekly Sonnet limit",
    "overage": "the extra usage limit",
}

WHERE_TO_GRANT = (
    "System Settings, Privacy & Security, for the app you start Spelunking from (Terminal, for example)"
)


def limit_message(kind: str | None, utilization: float | None, status: str) -> str:
    """One line about a usage limit Claude Code reported, or "" when there is
    nothing worth showing. It says what was reported, not how the user signed in."""
    window = _WINDOWS.get(kind or "", "its limit")
    if status == "rejected":
        return f"Claude usage has reached {window}. Spelunking can carry on when it resets."
    if status == "allowed_warning":
        if isinstance(utilization, (int, float)) and not isinstance(utilization, bool):
            return f"Claude usage is at {round(utilization * 100)}% of {window}."
        return f"Claude usage is close to {window}."
    if kind == "overage":
        # Nothing is refused, but from here on someone is billed for each task.
        return "Claude Code reports paid extra usage. From here on, Anthropic bills what tasks use."
    return ""


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def permissions_message(missing: list[str]) -> str:
    """What to do about macOS permissions that are off. "" when none are."""
    if not missing:
        return ""
    return (
        f"Spelunking needs {_join(list(missing))}. Turn {'it' if len(missing) == 1 else 'them'} on in "
        f"{WHERE_TO_GRANT}, then start Spelunking again."
    )
