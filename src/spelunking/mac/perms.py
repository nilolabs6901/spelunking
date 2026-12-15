"""macOS privacy permissions.

Checks are silent. Requests make macOS show its own prompt, which only the
person at the Mac can answer. Permissions belong to the app Spelunking was
started from (Terminal, for example), not to Spelunking itself.

Accessibility is checked with the event-posting preflight on purpose. On
macOS 26.5 the older AXIsProcessTrusted call was followed by the system's
Accessibility warning dialog even though it only asks for the current state.
"""

from __future__ import annotations

import ctypes

import Quartz

_CARBON = "/System/Library/Frameworks/Carbon.framework/Carbon"
_carbon = None


def accessibility_trusted() -> bool:
    """True when Spelunking may post mouse and keyboard events."""
    return bool(Quartz.CGPreflightPostEventAccess())


def input_monitoring_allowed() -> bool:
    """True when Spelunking may watch the user's input. Accessibility covers it too."""
    return bool(Quartz.CGPreflightListenEventAccess()) or accessibility_trusted()


def screen_capture_allowed() -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def secure_input_on() -> bool:
    """True while macOS secure keyboard entry is on.

    That is the case while a password field has the keyboard, or while an app
    such as Terminal has Secure Keyboard Entry switched on and is in front.
    macOS then hides every key press from other apps, so Spelunking's event tap
    cannot see Esc. This only reads a flag. It asks for nothing and shows nothing.
    """
    global _carbon
    try:
        if _carbon is None:
            lib = ctypes.CDLL(_CARBON)
            lib.IsSecureEventInputEnabled.restype = ctypes.c_ubyte
            lib.IsSecureEventInputEnabled.argtypes = []
            _carbon = lib
        return bool(_carbon.IsSecureEventInputEnabled())
    except (OSError, AttributeError):
        return False


def request_accessibility() -> None:
    Quartz.CGRequestPostEventAccess()


def request_input_monitoring() -> None:
    Quartz.CGRequestListenEventAccess()


def request_screen_capture() -> None:
    Quartz.CGRequestScreenCaptureAccess()


def missing() -> list[str]:
    """Permissions to turn on, named as System Settings names them.

    Watching input is not listed: it comes with Accessibility. If the event tap
    still cannot start with Accessibility on, Input Monitoring is asked for then.
    """
    names = []
    if not accessibility_trusted():
        names.append("Accessibility")
    if not screen_capture_allowed():
        names.append("Screen Recording")
    return names


def request(names: list[str]) -> None:
    """Have macOS show its own prompt for each named permission."""
    for name in names:
        if name == "Accessibility":
            request_accessibility()
        elif name == "Screen Recording":
            request_screen_capture()
        elif name == "Input Monitoring":
            request_input_monitoring()
