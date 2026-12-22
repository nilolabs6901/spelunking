import numpy as np

from orb_fixtures import disc_texture
from spelunking.ui.orb_render import FRAME, MARGIN, Look, OrbRenderer

PURPLE = Look(tint=(0.75, 0.35, 0.95), tint_amount=1.0)


def renderer():
    return OrbRenderer(disc_texture(), FRAME, 7)


def run(r, look, seconds, fps=30):
    out = None
    for _ in range(int(seconds * fps)):
        out = r.frame(1 / fps, look)
    return out


def band(frame, lo, hi):
    """The alpha values between lo and hi rim radii."""
    yy, xx = np.mgrid[0:FRAME, 0:FRAME]
    r = np.hypot(xx - 91.5, yy - 91.5) / (FRAME / 2 / MARGIN)
    return frame[..., 3][(r >= lo) & (r < hi)].astype(int)


def test_a_frame_is_premultiplied_rgba_with_empty_corners():
    f = renderer().frame(1 / 30, Look())
    assert f.shape == (FRAME, FRAME, 4) and f.dtype == np.uint8
    assert (f[..., :3].max(axis=2) <= f[..., 3]).all()
    assert band(f, MARGIN, 9.0).max() == 0
    assert f[92, 92, 3] >= 235


def test_the_same_inputs_give_the_same_frames():
    a, b = renderer(), renderer()
    for dt in (1 / 30, 1 / 20, 0.5):
        assert np.array_equal(a.frame(dt, Look()), b.frame(dt, Look()))


def test_it_moves_and_a_still_does_not():
    r = renderer()
    first = r.frame(1 / 30, Look()).astype(int)
    assert np.abs(run(r, Look(), 1.0).astype(int) - first).mean() > 0.5
    assert np.array_equal(r.still(Look()), r.still(Look()))


def test_more_energy_moves_it_faster():
    def change(energy):
        r, total = renderer(), 0.0
        last = r.frame(1 / 30, Look(energy=energy)).astype(int)
        for _ in range(30):
            now = r.frame(1 / 30, Look(energy=energy)).astype(int)
            total, last = total + np.abs(now - last).mean(), now
        return total

    assert change(2.6) > change(1.0) * 1.2


def test_sound_puts_rings_outside_the_rim():
    quiet, loud = run(renderer(), Look(), 1.0), run(renderer(), Look(level=1.0), 1.0)
    assert (band(loud, 1.05, 1.55) - band(quiet, 1.05, 1.55)).mean() > 5


def test_a_pulse_makes_a_ring_that_leaves_no_trace():
    plain, pulsed = renderer(), renderer()
    run(plain, Look(), 0.5), run(pulsed, Look(), 0.5)
    pulsed.pulse()
    a, b = plain.frame(0.1, Look()), pulsed.frame(0.1, Look())
    assert (band(b, 1.0, 1.4) - band(a, 1.0, 1.4)).mean() > 5
    assert np.array_equal(run(plain, Look(), 1.0), run(pulsed, Look(), 1.0))


def test_a_tint_recolors_the_ball_and_keeps_the_hot_core_white():
    f = run(renderer(), PURPLE, 1.5)
    r, g, b = (int(v) for v in f[92, 140, :3])
    assert b > r > g
    assert min(int(v) for v in f[92, 92, :3]) >= 200
    r, g, b = (int(v) for v in run(renderer(), Look(), 1.5)[92, 140, :3])
    assert b > g > r


def test_a_new_look_eases_in_and_a_still_shows_it_at_once():
    r = renderer()
    run(r, Look(), 0.5)
    first = int(r.frame(1 / 30, PURPLE)[92, 140, 1])
    assert first > int(run(r, PURPLE, 1.5)[92, 140, 1])
    r2, g2, b2 = (int(v) for v in renderer().still(PURPLE)[92, 140, :3])
    assert b2 > r2 > g2


def test_flicker_only_dims():
    a, b = renderer(), renderer()
    assert run(b, Look(flicker=1.0), 0.5).astype(int).sum() < run(a, Look(), 0.5).astype(int).sum()


def test_a_small_frame_is_the_same_moment_as_a_large_one():
    import numpy as np
    from PIL import Image

    from spelunking.ui.orb_render import Look, OrbRenderer

    from orb_fixtures import disc_texture

    look = Look(energy=2.0)
    mixed, plain = OrbRenderer(disc_texture(), 184, small=96), OrbRenderer(disc_texture(), 184)
    for _ in range(30):
        small = mixed.frame(1 / 20, look, small=True)
        plain.frame(1 / 20, look)
    assert small.shape == (96, 96, 4)
    after, never_small = mixed.frame(1 / 20, look), plain.frame(1 / 20, look)
    assert after.shape == (184, 184, 4) and np.array_equal(after, never_small)      # one clock for both sizes
    shrunk = np.asarray(Image.fromarray(never_small, "RGBA").resize((96, 96), Image.BOX), dtype=float)
    again = mixed.frame(0.0, look, small=True)
    assert np.abs(shrunk - again).mean() < 8.0                                       # and one picture
