"""Draws the orb: a prepared picture and a clock in, one frame out.

Plain numpy, no Qt, so it can be tested without a screen and run off the main
thread. Each frame takes one sample of the picture through a slowly moving
warp, so the picture stays sharp: the whole picture turns, the inside twists
back and forth, and the wisps outside wave and lick in and out. On top of that
come a shimmer in the bright parts, a breathing rim and halo, rings for sound
and for actions, sparks, and a colour for the state.

A texture is float32, (n, n, 4), premultiplied RGBA in 0 to 1, with the sphere
in the middle and its rim at 1 / MARGIN of the half side.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

MARGIN = 1.62  # half the frame's side, in rim radii: room for the wisps
FRAME = 184
CYAN = (0.45, 0.85, 1.0)

_NOISE = 256
_SPARKS = 26
_PULSE_S = 0.6
_TWO_PI = 2.0 * math.pi
_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


@dataclass(frozen=True)
class Look:
    """What the orb is asked to show. The renderer eases toward it."""

    energy: float = 1.0       # how fast everything moves
    gain: float = 1.0         # brightness
    halo: float = 1.0         # size of the glow
    tint: tuple[float, float, float] = CYAN
    tint_amount: float = 0.0
    level: float = 0.0        # sound level, 0 to 1
    flicker: float = 0.0
    sparks: bool = True


def smoothstep(a: float, b: float, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _tile(cells: int, seed: int) -> np.ndarray:
    """Smooth noise in 0 to 1 that repeats without a seam every _NOISE pixels."""
    grid = np.random.default_rng(seed).random((cells, cells)).astype(np.float32)
    big = Image.fromarray(np.tile(grid, (3, 3)), mode="F").resize((3 * _NOISE, 3 * _NOISE), Image.BICUBIC)
    out = np.asarray(big, dtype=np.float32)[_NOISE:2 * _NOISE, _NOISE:2 * _NOISE]
    out = out - out.min()
    return out / out.max()


def _noise(seed: int, cells: tuple[int, ...]) -> np.ndarray:
    out = sum(gain * _tile(c, seed + 11 * i) for i, (c, gain) in enumerate(zip(cells, (1.0, 0.5, 0.25))))
    out = out - out.min()
    return np.ascontiguousarray(out / out.max(), dtype=np.float32)


def _resized(texture: np.ndarray, side: int) -> np.ndarray:
    """The texture at the frame's own size, so sampling it never skips pixels."""
    texture = np.asarray(texture, dtype=np.float32)
    if texture.shape[0] != side:
        planes = [np.asarray(Image.fromarray(np.ascontiguousarray(texture[..., c]), mode="F")
                             .resize((side, side), Image.LANCZOS), dtype=np.float32) for c in range(4)]
        texture = np.clip(np.dstack(planes), 0.0, 1.0)
        texture[..., :3] = np.minimum(texture[..., :3], texture[..., 3:4])
    return np.ascontiguousarray(texture, dtype=np.float32)


class _Grid:
    """A frame size: the picture at that size, and where each pixel is around the ball."""

    def __init__(self, texture: np.ndarray, size: int) -> None:
        self.size = n = int(size)
        self.flat = _resized(texture, n).reshape(-1, 4)
        axis = ((np.arange(n, dtype=np.float32) + 0.5) / n * 2.0 - 1.0) * MARGIN
        self.x, self.y = np.meshgrid(axis, axis)
        self.r = r = np.hypot(self.x, self.y)
        self.theta = np.arctan2(self.y, self.x)
        self.inside = smoothstep(1.05, 0.97, r)
        self.reach = np.maximum(r - 1.0, 0.0)
        self.core = smoothstep(0.85, 0.2, r)
        self.edge = smoothstep(MARGIN, MARGIN - 0.12, r)
        self.shade = 0.34 * smoothstep(1.50, 1.0, r) * (1.0 - self.inside)
        self.near = r > 0.98
        index = np.clip(np.round((axis / MARGIN + 1.0) * 0.5 * (_NOISE - 1)).astype(np.int64), 0, _NOISE - 1)
        self.ix, self.iy = np.meshgrid(index, index)

    def shifted(self, noise: np.ndarray, dx: float, dy: float) -> np.ndarray:
        return noise[(self.iy + int(dy)) % _NOISE, (self.ix + int(dx)) % _NOISE]

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """The texture at positions given in rim radii, bilinear."""
        side = self.size
        u = np.clip((x / MARGIN + 1.0) * 0.5 * side - 0.5, 0.0, side - 1.001)
        v = np.clip((y / MARGIN + 1.0) * 0.5 * side - 0.5, 0.0, side - 1.001)
        u0, v0 = u.astype(np.int64), v.astype(np.int64)
        fu, fv = (u - u0)[..., None], (v - v0)[..., None]
        base, flat = v0 * side + u0, self.flat
        top = flat[base] * (1.0 - fu) + flat[base + 1] * fu
        bottom = flat[base + side] * (1.0 - fu) + flat[base + side + 1] * fu
        return top * (1.0 - fv) + bottom * fv


class OrbRenderer:
    """One clock and one look. It draws at the full size, and at `small` as well when that is given."""

    def __init__(self, texture: np.ndarray, size: int = FRAME, seed: int = 7, small: int = 0) -> None:
        self._full = _Grid(texture, size)
        self._small = _Grid(texture, small) if small else self._full
        self._wobble_a = _noise(seed + 100, (3, 6))
        self._wobble_b = _noise(seed + 200, (3, 6))
        self._shimmer = _noise(seed + 300, (7, 14, 28))
        self._sparks = np.random.default_rng(seed + 400).random((_SPARKS, 4)).astype(np.float32)
        self._t = self._flow = self._wob = self._shim = 0.0
        self._eased = {"energy": 1.0, "gain": 1.0, "halo": 1.0, "tint_amount": 0.0, "level": 0.0, "flicker": 0.0}
        self._tint = CYAN
        self._pulses: list[float] = []
        self._lock = threading.Lock()

    # -- what the window calls ------------------------------------------------

    def pulse(self) -> None:
        """An action happened now: one ring leaves the rim."""
        with self._lock:
            self._pulses.append(self._t)

    def frame(self, dt: float, look: Look, small: bool = False) -> np.ndarray:
        """Move the clock by dt seconds and draw. uint8, premultiplied RGBA."""
        dt = max(0.0, float(dt))
        slow, fast = 1.0 - math.exp(-dt / 0.22), 1.0 - math.exp(-dt / 0.08)
        eased = self._eased
        for key in ("energy", "gain", "halo", "tint_amount", "flicker"):
            eased[key] += (getattr(look, key) - eased[key]) * slow
        eased["level"] += (look.level - eased["level"]) * fast
        if look.tint_amount > 0.0:
            self._tint = look.tint
        energy = eased["energy"]
        self._t += dt
        self._flow += dt * energy
        self._wob += dt * (0.4 + 0.6 * energy)
        self._shim += dt * (0.5 + 0.5 * energy)
        with self._lock:
            self._pulses = [when for when in self._pulses if self._t - when < _PULSE_S]
            pulses = list(self._pulses)
        return self._draw(self._small if small else self._full, eased, self._tint, look.sparks, pulses)

    def still(self, look: Look, small: bool = False) -> np.ndarray:
        """The look as it is once eased in, at the clock as it stands."""
        values = {key: float(getattr(look, key)) for key in self._eased}
        tint = look.tint if look.tint_amount > 0.0 else self._tint
        return self._draw(self._small if small else self._full, values, tint, look.sparks, [])

    # -- drawing --------------------------------------------------------------

    def _draw(self, g: _Grid, v: dict, tint, sparks: bool, pulses: list[float]) -> np.ndarray:
        t, flow, r, theta = self._t, self._flow, g.r, g.theta
        inside, reach, core = g.inside, g.reach, g.core
        energy, level = v["energy"], v["level"]

        # The warp: one slow turn of the whole picture, a twist inside, waving wisps outside.
        whole = _TWO_PI * flow / 150.0
        turn_in = (0.11 * np.sin(_TWO_PI * flow / 5.3 + 2.2 * r)
                   + 0.06 * np.sin(_TWO_PI * flow / 3.1 - 3.1 * r + 1.3))
        turn_out = reach * (0.55 * np.sin(_TWO_PI * flow / 4.1 + 2.0 * theta + 2.0 * r)
                            + 0.30 * np.sin(_TWO_PI * flow / 2.7 - 3.0 * theta + 1.0))
        angle = theta - whole - (turn_in * inside + turn_out * (1.0 - inside))
        lick = 1.0 - 0.22 * np.sin(_TWO_PI * flow / 3.3 + 3.0 * theta) * np.sin(_TWO_PI * flow / 5.9 - 2.0 * theta + 0.7)
        radius = np.where(r > 1.0, 1.0 + reach * lick, r)
        amp = 0.022 * (0.5 + 0.5 * min(energy, 2.0))
        wx = amp * (2.0 * g.shifted(self._wobble_a, 9 * self._wob, 5 * self._wob) - 1.0)
        wy = amp * (2.0 * g.shifted(self._wobble_b, -6 * self._wob, 8 * self._wob) - 1.0)
        sampled = g.sample(radius * np.cos(angle) + wx, radius * np.sin(angle) + wy)
        color, alpha = sampled[..., :3], sampled[..., 3]

        # Light: shimmer in the bright parts, a slow pulse of the core, now and then a flash.
        hot = smoothstep(0.30, 0.85, color.max(axis=2))
        shimmer = g.shifted(self._shimmer, 31 * self._shim, 19 * self._shim)
        gain = 1.0 + 0.38 * np.maximum(shimmer - 0.45, 0.0) / 0.55 * hot
        gain = gain * (1.0 + 0.09 * math.sin(_TWO_PI * t / 3.7) * core)
        flash = max(0.0, math.sin(_TWO_PI * (t / 2.9 + 0.3 * math.sin(0.37 * t))) - 0.93) / 0.07
        gain = gain * (1.0 + 0.35 * flash * hot)
        gain = gain * (1.0 - 0.45 * v["flicker"] * (0.5 + 0.5 * math.sin(47.0 * t) * math.sin(31.0 * t)))
        color = color * (gain * v["gain"])[..., None]

        # The state's colour: a recolour that keeps the picture's light and dark.
        amount = v["tint_amount"]
        tint = np.asarray(tint, dtype=np.float32)
        if amount > 0.001:
            luma = color @ _LUMA
            white = smoothstep(0.58, 0.95, luma)[..., None]
            tinted = tint * np.minimum(luma * 1.55, 1.0)[..., None] * (1.0 - white) + white
            color = color + (tinted - color) * amount
        glow = np.asarray(CYAN, dtype=np.float32) + (tint - np.asarray(CYAN, dtype=np.float32)) * amount

        breath = 0.5 + 0.5 * math.sin(_TWO_PI * t / 4.6)
        light = np.where(g.near, (0.10 + 0.07 * breath) * v["halo"]
                         * np.exp(-reach / (0.20 * max(v["halo"], 0.05))), 0.0)
        light = light + (0.03 + 0.05 * breath + 0.50 * level) * np.exp(-((r - 1.0) / 0.030) ** 2)

        # Rings: three while there is sound, one for each recent action.
        rings = np.zeros_like(r)
        if level > 0.01:
            loud = level ** 0.7
            for k in range(3):
                p = (1.4 * t + k / 3.0) % 1.0
                rings = rings + 0.95 * loud * (1.0 - p) ** 1.3 * np.exp(-((r - (1.05 + 0.50 * p)) / (0.036 + 0.022 * p)) ** 2)
            color = color * (1.0 + 0.22 * loud)
        for when in pulses:
            age = t - when
            if 0.0 <= age < _PULSE_S:
                p = age / _PULSE_S
                rings = rings + 0.90 * (1.0 - p) ** 1.6 * np.exp(-((r - (1.0 + 0.55 * p)) / (0.034 + 0.03 * p)) ** 2)
                color = color * (1.0 + 0.5 * (1.0 - p) ** 3 * core)[..., None]
        color = color + (light + rings)[..., None] * glow

        if sparks:
            self._add_sparks(color, g.size, t, energy, glow)

        alpha = np.maximum(alpha, color.max(axis=2))
        # Rings block more of what is behind them, so they also read over a bright window.
        alpha = np.maximum(alpha, np.minimum(rings * 1.6, 0.9))
        # A soft shade under the wisps and the halo, so the glow reads over a bright window too.
        alpha = alpha + g.shade * (1.0 - alpha)

        alpha = np.clip(alpha * g.edge, 0.0, 1.0)
        color = np.minimum(np.clip(color * g.edge[..., None], 0.0, 1.0), alpha[..., None])
        out = np.empty((g.size, g.size, 4), dtype=np.uint8)
        out[..., :3] = color * 255.0 + 0.5
        out[..., 3] = alpha * 255.0 + 0.5
        return out

    def _add_sparks(self, color: np.ndarray, n: int, t: float, energy: float, glow: np.ndarray) -> None:
        period, offset, angle, drift = (self._sparks[:, i] for i in range(4))
        life = 2.4 + 2.6 * period
        cycle, p = np.divmod(t * (0.6 + 0.4 * energy) / life + offset, 1.0)
        direction = _TWO_PI * ((angle * 977.0 + cycle * 0.6180339) % 1.0) + (drift - 0.5) * 1.6 * p
        distance = 1.03 + 0.52 * p ** 0.8
        strength = 0.9 * (1.0 - p) ** 2 * np.minimum(1.0, p * 9.0)
        px = (distance * np.cos(direction) / MARGIN + 1.0) * 0.5 * n - 0.5
        py = (distance * np.sin(direction) / MARGIN + 1.0) * 0.5 * n - 0.5
        x0, y0 = np.floor(px).astype(np.int64), np.floor(py).astype(np.int64)
        fx, fy = px - x0, py - y0
        tone = 0.6 * glow + 0.4
        for dx, dy, weight in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)),
                               (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
            xs, ys = x0 + dx, y0 + dy
            ok = (xs >= 0) & (xs < n) & (ys >= 0) & (ys < n)
            np.add.at(color, (ys[ok], xs[ok]), (strength * weight)[ok, None] * tone)
