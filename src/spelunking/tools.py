"""The tools Claude uses to see and operate the Mac.

Claude speaks screenshot pixels. This module is the only place that converts
them to logical points, and every call passes the Gate before it runs.
"""

from __future__ import annotations

import asyncio
import base64
import math
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol
from urllib.parse import urlparse

from .config import Config
from .control import Aborted, Controller
from .gate import REFUSED_STOPPED, Gate, Refused
from .keys import MOD_ALIASES, parse_combo
from .screen import Screen, Shot

SETTLE = {
    "click": 0.35,
    "multi_click": 0.45,
    "drag": 0.4,
    "scroll": 0.25,
    "type_text": 0.2,
    "key": 0.3,
    "move": 0.1,
    "open_app": 1.2,
    "open_url": 1.5,
}
MAX_WAIT_S = 10.0
MAX_TEXT = 4000
NAMED_COLORS = {
    "white", "black", "red", "green", "blue", "yellow", "orange", "purple", "pink", "gray",
    "grey", "cyan", "magenta", "navy", "teal", "brown", "gold", "silver", "lime", "maroon",
    "olive", "aqua", "fuchsia", "indigo", "violet",
}
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class OverlaySink(Protocol):
    """What the tools draw on. Coordinates are logical points."""

    def caption(self, text: str, kind: str = "info") -> None: ...
    def annotate(self, shape: str, points: tuple[float, ...], label: str | None, seconds: float) -> None: ...
    def clear_annotations(self) -> None: ...
    def cursor(self, x: float, y: float, click: bool = False) -> None: ...
    def set_caption_style(self, text_color: str | None, background_color: str | None) -> None: ...


class NullOverlay:
    def caption(self, text, kind="info"): pass
    def annotate(self, shape, points, label, seconds): pass
    def clear_annotations(self): pass
    def cursor(self, x, y, click=False): pass
    def set_caption_style(self, text_color, background_color): pass


class Confirmer(Protocol):
    async def ask(self, summary: str) -> tuple[bool, str]: ...


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict


class BadArgs(Exception):
    pass


def _obj(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required}


_X = {"type": "number", "description": "Screenshot x in pixels."}
_Y = {"type": "number", "description": "Screenshot y in pixels."}
_OBSERVE = {
    "type": "boolean",
    "description": (
        "Default true: the result includes a screenshot taken after the action settles. "
        "Pass false on every action except the last when you send several actions in one turn."
    ),
}

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        "screenshot",
        "Capture the screen. Coordinates for every other tool are pixels of this image, origin at the top left.",
        _obj({}, []),
    ),
    ToolSpec(
        "zoom",
        "Look closely at a region, for small text or dense controls. Give two opposite corners in "
        "screenshot coordinates. The result is only for reading: actions still use full-screenshot coordinates.",
        _obj({"x0": _X, "y0": _Y, "x1": _X, "y1": _Y}, ["x0", "y0", "x1", "y1"]),
    ),
    ToolSpec(
        "click",
        "Click at a point. count 2 double-clicks and 3 triple-clicks. modifiers are held during the "
        'click, for example "cmd" or "shift+alt".',
        _obj(
            {
                "x": _X, "y": _Y,
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 3},
                "modifiers": {"type": "string"},
                "observe": _OBSERVE,
            },
            ["x", "y"],
        ),
    ),
    ToolSpec(
        "move",
        "Move the pointer without clicking, for example to hover.",
        _obj({"x": _X, "y": _Y, "observe": _OBSERVE}, ["x", "y"]),
    ),
    ToolSpec(
        "drag",
        "Press at (x0, y0), drag to (x1, y1) and release.",
        _obj({"x0": _X, "y0": _Y, "x1": _X, "y1": _Y, "observe": _OBSERVE}, ["x0", "y0", "x1", "y1"]),
    ),
    ToolSpec(
        "scroll",
        "Scroll at a point. amount is in wheel clicks, default 3.",
        _obj(
            {
                "x": _X, "y": _Y,
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "minimum": 1, "maximum": 30},
                "observe": _OBSERVE,
            },
            ["x", "y", "direction"],
        ),
    ),
    ToolSpec(
        "type_text",
        "Type text at the keyboard focus. Newlines press Return and tabs press Tab. Where Return "
        "sends or submits (chat apps, search boxes, many forms) a newline sends too: there, type one "
        "line at a time and use the key tool with shift+return for a line break. Click the field "
        "first if it may not have focus.",
        _obj({"text": {"type": "string"}, "observe": _OBSERVE}, ["text"]),
    ),
    ToolSpec(
        "key",
        'Press a key or shortcut, for example "Return", "cmd+s", "cmd+shift+4", "escape" or "down". '
        'Modifiers are cmd, ctrl, alt, shift and fn. "delete" is the Mac Delete (backspace) key and '
        '"forwarddelete" deletes forward. repeat presses it several times.',
        _obj(
            {
                "keys": {"type": "string"},
                "repeat": {"type": "integer", "minimum": 1, "maximum": 50},
                "observe": _OBSERVE,
            },
            ["keys"],
        ),
    ),
    ToolSpec(
        "wait",
        "Wait for something to load, then get a screenshot. At most 10 seconds.",
        _obj({"seconds": {"type": "number"}}, ["seconds"]),
    ),
    ToolSpec(
        "open_app",
        'Open or switch to an application by name, for example "Safari" or "System Settings". '
        "Faster and more reliable than clicking the Dock.",
        _obj({"name": {"type": "string"}, "observe": _OBSERVE}, ["name"]),
    ),
    ToolSpec(
        "open_url",
        "Open an http or https address in the default browser.",
        _obj({"url": {"type": "string"}, "observe": _OBSERVE}, ["url"]),
    ),
    ToolSpec(
        "annotate",
        "Draw on the user's screen to point something out: a circle at (x, y), a box from (x, y) to "
        "(x2, y2), an arrow from (x, y) to (x2, y2), or a text label at (x, y). Use it to show the "
        "user where to look or click. It disappears after `seconds`, default 6.",
        _obj(
            {
                "shape": {"type": "string", "enum": ["circle", "box", "arrow", "label"]},
                "x": _X, "y": _Y, "x2": _X, "y2": _Y,
                "radius": {"type": "number", "description": "Circle radius in screenshot pixels, default 28."},
                "label": {"type": "string"},
                "seconds": {"type": "number"},
            },
            ["shape", "x", "y"],
        ),
    ),
    ToolSpec("clear_annotations", "Remove everything drawn with annotate.", _obj({}, [])),
    ToolSpec(
        "confirm",
        "Ask the user to approve before a consequential step: sending a message or email, posting, "
        "deleting, buying or paying, submitting a form that commits something, installing software, "
        "or changing system settings. summary says exactly what will happen in one short sentence. "
        "Wait for the answer and obey it. After a no, leave everything as it is.",
        _obj({"summary": {"type": "string"}}, ["summary"]),
    ),
    ToolSpec(
        "set_caption_style",
        'Change how your captions look when the user asks. Colors are names like "white" or hex like "#1E90FF".',
        _obj({"text_color": {"type": "string"}, "background_color": {"type": "string"}}, []),
    ),
]


def default_opener(kind: str, value: str) -> None:
    """Open an app by name or a URL with the macOS `open` command."""
    cmd = ["/usr/bin/open", "-a", value] if kind == "app" else ["/usr/bin/open", value]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "open failed").strip())


def _ok(text: str, extra: list[dict] | None = None) -> dict:
    return {"content": [{"type": "text", "text": text}, *(extra or [])], "is_error": False}


def _error(text: str) -> dict:
    return {"content": [{"type": "text", "text": text}], "is_error": True}


def _fmt(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:.1f}"


def _number(args: dict, key: str, default: float | None = None) -> float:
    if key not in args or args[key] is None:
        if default is None:
            raise BadArgs(f"Missing required argument: {key}")
        return default
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BadArgs(f"{key} must be a number")
    return float(value)


def _integer(args: dict, key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not float(value).is_integer():
        raise BadArgs(f"{key} must be a whole number")
    value = int(value)
    if not low <= value <= high:
        raise BadArgs(f"{key} must be between {low} and {high}")
    return value


def _string(args: dict, key: str, max_len: int, required: bool = True) -> str | None:
    value = args.get(key)
    if value is None:
        if required:
            raise BadArgs(f"Missing required argument: {key}")
        return None
    if not isinstance(value, str):
        raise BadArgs(f"{key} must be text")
    if len(value) > max_len:
        raise BadArgs(f"{key} is too long (limit {max_len} characters)")
    return value


def _flag(args: dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise BadArgs(f"{key} must be true or false")
    return value


def _image_block(shot: Shot) -> dict:
    return {"type": "image", "data": base64.b64encode(shot.data).decode("ascii"), "mimeType": shot.mime}


# Arguments whose values come from a short fixed list, so they are safe to log.
_PLAIN_ARGS = frozenset({"button", "direction", "shape", "modifiers", "text_color", "background_color"})


def _loggable_keys(keys: str) -> str:
    """A shortcut or a named key as written. A single character is not logged:
    a run of them would spell out what was typed."""
    try:
        combo = parse_combo(keys)
    except ValueError:
        return f"<{len(keys)} chars>"
    if combo.mods or len(combo.key) > 1:
        return str(combo)
    return "<1 key>"


# How long a cancelled call waits for its worker thread to notice and stop.
WORKER_STOP_WAIT_S = 2.0


class _Job:
    """One blocking call running in a worker thread."""

    def __init__(self) -> None:
        self.cancelled = False
        self.done = threading.Event()


CUT_SHORT = (
    "Cut short: the user took control or sent a new instruction while this was running, so "
    "part of it may already have happened. Take a new screenshot before acting."
)

class ToolRunner:
    def __init__(
        self,
        controller: Controller,
        screen: Screen,
        gate: Gate,
        overlay: OverlaySink,
        confirmer: Confirmer,
        config: Config,
        opener: Callable[[str, str], None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.controller = controller
        self.screen = screen
        self.gate = gate
        self.overlay = overlay
        self.confirmer = confirmer
        self.config = config
        self.opener = opener or default_opener
        self._sleep = sleep
        self._log = log or (lambda line: None)
        # A motion in progress stops as soon as the user takes over, opens the bar,
        # sends a new instruction or stops the session, or when its call is cancelled.
        controller.should_abort = lambda: (
            gate.killed or gate.stale or gate.paused or self._worker_cancelled()
            or bool(controller.blocked())
        )
        self._serial: tuple[asyncio.AbstractEventLoop, asyncio.Lock] | None = None
        self._jobs: dict[int, _Job] = {}  # worker thread id -> the blocking call it runs
        self._job: _Job | None = None  # the blocking call of the tool call in progress
        self._handlers: dict[str, Callable[[dict], Awaitable[dict]]] = {
            "screenshot": self._screenshot,
            "zoom": self._zoom,
            "click": self._click,
            "move": self._move,
            "drag": self._drag,
            "scroll": self._scroll,
            "type_text": self._type_text,
            "key": self._key,
            "wait": self._wait,
            "open_app": self._open_app,
            "open_url": self._open_url,
            "annotate": self._annotate,
            "clear_annotations": self._clear_annotations,
            "confirm": self._confirm,
            "set_caption_style": self._set_caption_style,
        }

    @property
    def tool_names(self) -> list[str]:
        return list(self._handlers)

    async def call(self, name: str, args: dict | None) -> dict:
        """Run one tool. Always returns a result dict, never raises (except cancellation)."""
        args = args or {}
        handler = self._handlers.get(name)
        if handler is None:
            return _error(f"Unknown tool: {name}")
        # One tool at a time, in the order they were asked for. Two actions must
        # never drive the mouse at once, however the host schedules a batch.
        async with self._one_at_a_time():
            self._log_call(name, args)
            try:
                return await handler(args)
            except BadArgs as bad:
                return _error(str(bad))
            except Refused as refused:
                return _error(refused.reason)
            except Aborted:
                self._release()
                if self.gate.killed:
                    return _error(REFUSED_STOPPED)
                return _error(self.controller.blocked() or CUT_SHORT)
            except asyncio.CancelledError:
                # The host dropped this call (a steer, a lost connection). The worker
                # thread does not stop by itself: tell it to, and do not return, or
                # let the next call start, until it has.
                try:
                    await self._stop_worker()
                finally:
                    self._release()
                raise
            except Exception as exc:  # a tool must never take the session down
                self._release()
                self._log(f"{name} failed: {type(exc).__name__}: {exc}")
                return _error(f"{name} failed: {exc}")

    async def instruction_view(self) -> list[dict]:
        """A picture of the screen to send along with an instruction.

        Zero or one image block in the form the Anthropic API takes. Empty when
        the picture could not stand as Claude's view: the task was stopped, the
        user has control, the user did something while it was taken, or the
        capture failed. The instruction then goes out alone and Claude starts
        with a screenshot.
        """
        async with self._one_at_a_time():
            if self.gate.killed or self.gate.paused:
                return []
            seen = self.gate.activity_count
            try:
                shot = await asyncio.to_thread(self.screen.capture)
            except Exception as exc:
                self._log(f"view for the instruction failed: {type(exc).__name__}")
                return []
            self.gate.mark_fresh(seen)
            if self.gate.stale or self.gate.killed:
                return []
            self._log("view sent with the instruction")
            return [{
                "type": "image",
                "source": {"type": "base64", "media_type": shot.mime,
                           "data": base64.b64encode(shot.data).decode("ascii")},
            }]

    def _one_at_a_time(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._serial is None or self._serial[0] is not loop:
            self._serial = (loop, asyncio.Lock())
        return self._serial[1]

    # -- helpers -------------------------------------------------------------

    def _blocking(self, fn: Callable, *args) -> Awaitable:
        """Run a blocking call (the mouse, the keyboard, `open`) in a worker thread."""
        job = _Job()

        def work():
            ident = threading.get_ident()
            self._jobs[ident] = job
            try:
                return fn(*args)
            finally:
                self._jobs.pop(ident, None)
                job.done.set()

        self._job = job
        return asyncio.to_thread(work)

    def _worker_cancelled(self) -> bool:
        """True on a worker thread whose tool call has been cancelled."""
        job = self._jobs.get(threading.get_ident())
        return job is not None and job.cancelled

    async def _stop_worker(self) -> None:
        job, self._job = self._job, None
        if job is None or job.done.is_set():
            return
        job.cancelled = True
        deadline = time.monotonic() + WORKER_STOP_WAIT_S
        while not job.done.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.005)
        if not job.done.is_set():
            self._log("a cancelled action did not stop in time")

    async def _ready_to_act(self, posts_input: bool = True) -> None:
        """Wait out a pause, then refuse if an action must not run now.

        `posts_input` is False for opening an app or an address. Those press no
        key and click nothing, so they stay allowed while a password field has
        the keyboard, which lets Claude move away from it.
        """
        await self.gate.checkpoint(action=True)
        reason = self.controller.blocked() if posts_input else ""
        if reason:
            raise Refused(reason)

    def _log_call(self, name: str, args: dict) -> None:
        """Log the tool and its numbers. Never what was typed, said, shown or opened."""
        parts = [name]
        for key in sorted(args):
            value = args[key]
            if isinstance(value, (bool, int, float)):
                parts.append(f"{key}={value}")
            elif not isinstance(value, str):
                parts.append(f"{key}=<{type(value).__name__}>")
            elif key in _PLAIN_ARGS and len(value) <= 24:
                parts.append(f"{key}={value}")
            elif (name, key) == ("key", "keys"):
                parts.append(f"keys={_loggable_keys(value)}")
            elif (name, key) == ("open_app", "name"):
                parts.append(f"name={value[:40]}")
            elif (name, key) == ("open_url", "url"):
                parts.append(f"url={urlparse(value).hostname or '<address>'}")
            else:
                parts.append(f"{key}=<{len(value)} chars>")
        self._log(" ".join(parts))

    def _release(self) -> None:
        try:
            self.controller.release_all()
        except Exception as exc:
            self._log(f"release_all failed: {exc}")

    def _point(self, args: dict, xk: str = "x", yk: str = "y") -> tuple[float, float, float, float]:
        """Validated point: (model x, model y, logical x, logical y)."""
        x, y = _number(args, xk), _number(args, yk)
        geo = self.screen.geometry()
        if not geo.contains(x, y):
            raise BadArgs(f"({_fmt(x)}, {_fmt(y)}) is outside the {geo.model_w}x{geo.model_h} screenshot.")
        lx, ly = geo.to_logical(x, y)
        return x, y, lx, ly

    async def _fresh_view(self) -> list[dict]:
        """Capture the screen and mark the view fresh unless the user moved meanwhile."""
        seen = self.gate.activity_count
        shot = await asyncio.to_thread(self.screen.capture)
        self.gate.mark_fresh(seen)
        return [_image_block(shot)]

    async def _finish(self, message: str, settle: float, observe: bool) -> dict:
        if settle > 0:
            await self._sleep(settle * self.config.settle_scale)
        if self.gate.stale:
            return _ok(
                f"{message} Your view went out of date during this action (the user took control or "
                "sent a new instruction), so no screenshot was taken. Take a new screenshot before acting."
            )
        if not observe:
            return _ok(message)
        try:
            image = await self._fresh_view()
        except Exception as exc:
            # The action happened and only the look afterwards failed. Reporting
            # a failure here would invite Claude to do the action a second time.
            self.gate.mark_stale()
            self._log(f"screenshot after an action failed: {type(exc).__name__}: {exc}")
            return _ok(
                f"{message} It was carried out, but the screenshot afterwards failed ({exc}). "
                "Take a new screenshot before acting."
            )
        return _ok(message, image)

    # -- looking -------------------------------------------------------------

    async def _screenshot(self, args: dict) -> dict:
        await self.gate.checkpoint(action=False)
        geo = self.screen.geometry()
        image = await self._fresh_view()
        parts = [f"Screenshot {geo.model_w}x{geo.model_h}."]
        try:
            mx, my = geo.to_model(*self.controller.position())
            parts.append(f"Pointer at ({mx}, {my}).")
            app = await asyncio.to_thread(self.screen.frontmost_app)
            if app:
                parts.append(f"Front app: {app}.")
        except Exception as exc:
            self._log(f"screenshot details unavailable: {exc}")
        return _ok(" ".join(parts), image)

    async def _zoom(self, args: dict) -> dict:
        x0, y0 = _number(args, "x0"), _number(args, "y0")
        x1, y1 = _number(args, "x1"), _number(args, "y1")
        geo = self.screen.geometry()
        if max(x0, x1) < 0 or min(x0, x1) >= geo.model_w or max(y0, y1) < 0 or min(y0, y1) >= geo.model_h:
            raise BadArgs(f"The region is outside the {geo.model_w}x{geo.model_h} screenshot.")
        box = geo.region_to_pixels(x0, y0, x1, y1)
        await self.gate.checkpoint(action=False)
        shot = await asyncio.to_thread(self.screen.capture_region, box)
        return _ok(
            f"Zoomed view of ({_fmt(x0)}, {_fmt(y0)}) to ({_fmt(x1)}, {_fmt(y1)}). "
            "For actions, keep using coordinates from the full screenshot.",
            [_image_block(shot)],
        )

    async def _wait(self, args: dict) -> dict:
        seconds = min(MAX_WAIT_S, max(0.1, _number(args, "seconds")))
        await self.gate.checkpoint(action=False)
        await self._sleep(seconds)
        return await self._finish(f"Waited {_fmt(seconds)} s.", 0.0, True)

    # -- acting --------------------------------------------------------------

    async def _click(self, args: dict) -> dict:
        x, y, lx, ly = self._point(args)
        button = args.get("button") or "left"
        if button not in ("left", "right", "middle"):
            raise BadArgs("button must be left, right or middle")
        count = _integer(args, "count", 1, 1, 3)
        mods = self._modifiers(args.get("modifiers"))
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        self.controller.speed = self.config.mouse_speed
        self.overlay.cursor(lx, ly, True)
        await self._blocking(self.controller.click, lx, ly, button, count, mods)
        settle = SETTLE["multi_click"] if count > 1 else SETTLE["click"]
        return await self._finish(f"Clicked ({_fmt(x)}, {_fmt(y)}).", settle, observe)

    @staticmethod
    def _modifiers(value) -> frozenset[str]:
        if value is None or value == "":
            return frozenset()
        if not isinstance(value, str):
            raise BadArgs("modifiers must be text")
        mods = set()
        for token in value.split("+"):
            mod = MOD_ALIASES.get(token.strip().lower())
            if mod is None:
                raise BadArgs(f"Unknown modifier: {token.strip()!r}")
            mods.add(mod)
        return frozenset(mods)

    async def _move(self, args: dict) -> dict:
        x, y, lx, ly = self._point(args)
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        self.overlay.cursor(lx, ly, False)
        await self._blocking(self.controller.move, lx, ly, self.config.mouse_speed)
        return await self._finish(f"Moved to ({_fmt(x)}, {_fmt(y)}).", SETTLE["move"], observe)

    async def _drag(self, args: dict) -> dict:
        x0, y0, lx0, ly0 = self._point(args, "x0", "y0")
        x1, y1, lx1, ly1 = self._point(args, "x1", "y1")
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        self.overlay.cursor(lx1, ly1, False)
        await self._blocking(self.controller.drag, lx0, ly0, lx1, ly1, self.config.mouse_speed)
        return await self._finish(
            f"Dragged from ({_fmt(x0)}, {_fmt(y0)}) to ({_fmt(x1)}, {_fmt(y1)}).", SETTLE["drag"], observe
        )

    async def _scroll(self, args: dict) -> dict:
        x, y, lx, ly = self._point(args)
        direction = args.get("direction")
        if direction not in ("up", "down", "left", "right"):
            raise BadArgs("direction must be up, down, left or right")
        amount = _integer(args, "amount", 3, 1, 30)
        dx = {"left": -amount, "right": amount}.get(direction, 0)
        dy = {"up": amount, "down": -amount}.get(direction, 0)
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        self.controller.speed = self.config.mouse_speed
        self.overlay.cursor(lx, ly, False)
        await self._blocking(self.controller.scroll, lx, ly, dx, dy)
        return await self._finish(f"Scrolled {direction} {amount}.", SETTLE["scroll"], observe)

    async def _type_text(self, args: dict) -> dict:
        text = _string(args, "text", MAX_TEXT)
        if not text:
            raise BadArgs("text must not be empty")
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        await self._blocking(self.controller.type_text, text)
        return await self._finish(f"Typed {len(text)} characters.", SETTLE["type_text"], observe)

    async def _key(self, args: dict) -> dict:
        keys = _string(args, "keys", 60)
        try:
            combo = parse_combo(keys)
        except ValueError as err:
            raise BadArgs(f"Cannot press {keys!r}: {err}") from None
        repeat = _integer(args, "repeat", 1, 1, 50)
        observe = _flag(args, "observe", True)
        await self._ready_to_act()
        await self._blocking(self.controller.key, combo, repeat)
        times = f" {repeat} times" if repeat > 1 else ""
        return await self._finish(f"Pressed {combo}{times}.", SETTLE["key"], observe)

    async def _open_app(self, args: dict) -> dict:
        name = (_string(args, "name", 100) or "").strip()
        if not name or name.startswith("-") or any(ord(c) < 32 for c in name):
            raise BadArgs("name must be an application name such as Safari")
        observe = _flag(args, "observe", True)
        await self._ready_to_act(posts_input=False)
        try:
            await self._blocking(self.opener, "app", name)
        except Exception as exc:
            return _error(f"Could not open {name}: {exc}")
        return await self._finish(f"Opened {name}.", SETTLE["open_app"], observe)

    async def _open_url(self, args: dict) -> dict:
        url = (_string(args, "url", 2000) or "").strip()
        parsed = urlparse(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or any(c.isspace() or ord(c) < 32 for c in url)
        ):
            raise BadArgs("url must be a full http or https address")
        observe = _flag(args, "observe", True)
        await self._ready_to_act(posts_input=False)
        try:
            await self._blocking(self.opener, "url", url)
        except Exception as exc:
            return _error(f"Could not open the address: {exc}")
        return await self._finish("Opened the address.", SETTLE["open_url"], observe)

    # -- talking to the user -------------------------------------------------

    async def _annotate(self, args: dict) -> dict:
        shape = args.get("shape")
        if shape not in ("circle", "box", "arrow", "label"):
            raise BadArgs("shape must be circle, box, arrow or label")
        _, _, lx, ly = self._point(args)
        label = _string(args, "label", 80, required=False)
        label = label.strip() if label else None
        seconds = min(60.0, max(1.0, _number(args, "seconds", 6.0)))
        geo = self.screen.geometry()
        if shape in ("box", "arrow"):
            if "x2" not in args or "y2" not in args:
                raise BadArgs(f"{shape} needs x2 and y2")
            _, _, lx2, ly2 = self._point(args, "x2", "y2")
            points: tuple[float, ...] = (lx, ly, lx2, ly2)
        elif shape == "circle":
            radius = min(400.0, max(6.0, _number(args, "radius", 28.0)))
            points = (lx, ly, radius * geo.logical_w / geo.model_w)
        else:
            if not label:
                raise BadArgs("label needs the text to show")
            points = (lx, ly)
        await self.gate.checkpoint(action=False)
        self.overlay.annotate(shape, points, label, seconds)
        return _ok("Drawn.")

    async def _clear_annotations(self, args: dict) -> dict:
        self.overlay.clear_annotations()
        return _ok("Cleared.")

    async def _confirm(self, args: dict) -> dict:
        summary = (_string(args, "summary", 300) or "").strip()
        if not summary:
            raise BadArgs("summary must say what will happen")
        await self.gate.checkpoint(action=False)
        approved, note = await self.confirmer.ask(summary)
        if not approved:
            note = (note or "").strip()
            if note:
                # The no came with more: what the user wants instead, or a stop.
                # Nothing in code holds Claude back here, so the reply says it.
                return _ok(
                    f"Denied by the user. {note} Do not do what you asked about, and do not close, "
                    "discard or undo anything unless the user's new instruction asks for it."
                )
            # A plain no. Whatever is open stays open: from here on every action
            # is refused until the user gives a new instruction.
            self.gate.deny()
            return _ok(
                "Denied by the user. Leave everything exactly as it is: do not close, discard, "
                "undo or tidy up anything. Say in one short sentence what you left open, then stop."
            )
        self.gate.clear_denial()
        # Approving usually means the user touched the mouse. Wait for them to
        # settle and hand back a current view so the next action is not stale.
        await self.gate.checkpoint(action=False)
        return _ok("Approved by the user.", await self._fresh_view())

    async def _set_caption_style(self, args: dict) -> dict:
        text_color = self._color(args.get("text_color"), "text_color")
        background = self._color(args.get("background_color"), "background_color")
        if text_color is None and background is None:
            raise BadArgs("Give text_color, background_color or both")
        self.overlay.set_caption_style(text_color, background)
        return _ok("Caption style updated.")

    @staticmethod
    def _color(value, key: str) -> str | None:
        if value is None or value == "":
            return None
        if isinstance(value, str) and (_HEX_COLOR.match(value) or value.lower() in NAMED_COLORS):
            return value
        raise BadArgs(f"{key} must be a color name or hex like #1E90FF")
