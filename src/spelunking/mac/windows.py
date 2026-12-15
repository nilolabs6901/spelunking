"""Window levels, focus and app activation through AppKit.

Call these from the main thread. Every function fails soft: styling is
cosmetic next to the rest of the app, and a bad window handle must not crash it.
"""

from __future__ import annotations

import AppKit
import objc

# Above menus and popovers (level 101), so those stay in the capture taken
# beneath Spelunking's own windows. The bar sits one level above the overlay.
OVERLAY_LEVEL = 1000
BAR_LEVEL = OVERLAY_LEVEL + 1

_EVERYWHERE = (
    AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
    | AppKit.NSWindowCollectionBehaviorStationary
    | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
    | AppKit.NSWindowCollectionBehaviorIgnoresCycle
)


def _nswindow(widget):
    view = objc.objc_object(c_void_p=int(widget.winId()))
    return view.window()


def _style(widget, level: int, click_through: bool) -> bool:
    try:
        window = _nswindow(widget)
        if window is None:
            return False
        window.setLevel_(level)
        window.setCollectionBehavior_(_EVERYWHERE)
        window.setHidesOnDeactivate_(False)
        window.setIgnoresMouseEvents_(click_through)
        if click_through:
            window.setOpaque_(False)
            window.setBackgroundColor_(AppKit.NSColor.clearColor())
            window.setHasShadow_(False)
        return True
    except Exception:
        return False


def style_overlay(widget) -> bool:
    """Float the overlay over everything, on every Space, and let clicks through."""
    return _style(widget, OVERLAY_LEVEL, True)


def style_bar(widget) -> bool:
    """Float the bar above the overlay on every Space."""
    return _style(widget, BAR_LEVEL, False)


def set_click_through(widget, on: bool) -> bool:
    """Let mouse clicks pass through a window to whatever is beneath it, or stop doing so."""
    try:
        window = _nswindow(widget)
        if window is None:
            return False
        window.setIgnoresMouseEvents_(bool(on))
        return True
    except Exception:
        return False


def window_number(widget) -> int:
    """The window's id as screen capture knows it. 0 when unavailable."""
    try:
        window = _nswindow(widget)
        return int(window.windowNumber()) if window is not None else 0
    except Exception:
        return 0


def frontmost_app() -> tuple[int, str] | None:
    try:
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        name = app.localizedName()
        if not name:
            return None
        return (int(app.processIdentifier()), str(name))
    except Exception:
        return None


def activate(pid: int) -> bool:
    """Bring another app to the front, handing it focus from Spelunking."""
    try:
        target = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if target is None:
            return False
        app = AppKit.NSApplication.sharedApplication()
        if app.respondsToSelector_("yieldActivationToApplication:"):
            app.yieldActivationToApplication_(target)
        if target.respondsToSelector_("activateFromApplication:options:"):
            me = AppKit.NSRunningApplication.currentApplication()
            return bool(target.activateFromApplication_options_(me, 0))
        return bool(target.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps))
    except Exception:
        return False


def activate_self() -> bool:
    """Bring Spelunking to the front so the bar can take typing."""
    try:
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        return True
    except Exception:
        return False


def hide_from_dock() -> bool:
    """Run as an accessory: no Dock icon and no entry in the app switcher."""
    try:
        AppKit.NSApplication.sharedApplication().setActivationPolicy_(
            AppKit.NSApplicationActivationPolicyAccessory)
        return True
    except Exception:
        return False
