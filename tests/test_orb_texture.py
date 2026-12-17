import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from spelunking.ui.orb_render import Look, OrbRenderer
from spelunking.ui.orb_texture import builtin_texture, circle_check, load_texture, prepare


def source():
    """800 by 600, black. A blue ball at (430, 290), radius 150. A bright blob to its
    right at 1.25 radii and a faint one (12 of 255) to its left at 1.30 radii."""
    img = Image.new("RGB", (800, 600), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([280, 140, 580, 440], fill=(30, 120, 240))
    d.ellipse([430 + 187 - 14, 290 - 14, 430 + 187 + 14, 290 + 14], fill=(230, 240, 255))
    d.ellipse([430 - 195 - 14, 290 - 14, 430 - 195 + 14, 290 + 14], fill=(12, 12, 12))
    return img


def test_prepare_cuts_a_square_with_the_ball_in_the_middle():
    out = prepare(source(), 430, 290, 150)
    assert out.mode == "RGBA" and out.size == (512, 512)
    px, rim = out.load(), 256 / 1.62
    assert px[256, 256][3] >= 240 and px[256 + int(rim * 0.9), 256][3] >= 240
    assert px[256 + int(rim * 1.25), 256][3] >= 120      # a bright wisp keeps its light
    assert px[256 - int(rim * 1.30), 256][3] == 0        # the backdrop's haze is dropped
    assert px[3, 3][3] == 0 and px[508, 256][3] == 0     # the edge fades out


def test_prepare_keeps_transparency_that_is_already_there():
    img = source().convert("RGBA")
    img.putalpha(Image.new("L", img.size, 0))
    assert prepare(img, 430, 290, 150).getextrema()[3] == (0, 0)


def test_circle_check_draws_on_a_copy():
    img = source()
    out = circle_check(img, 430, 290, 150)
    assert out.size == img.size and out.getpixel((580, 290)) != img.getpixel((580, 290))
    assert img.getpixel((580, 290)) == source().getpixel((580, 290))


def test_a_prepared_file_loads_as_a_texture(tmp_path):
    prepare(source(), 430, 290, 150).save(tmp_path / "orb.png")
    tex, why = load_texture(tmp_path / "orb.png")
    assert why == "" and tex.dtype == np.float32 and tex.shape == (512, 512, 4)
    assert (tex[..., :3].max(axis=2) <= tex[..., 3] + 1e-6).all()
    OrbRenderer(tex).frame(1 / 30, Look())


def test_a_file_that_cannot_be_the_orb_says_why(tmp_path):          # Review Focus 4
    good = prepare(source(), 430, 290, 150)
    cases = {
        "it is not a picture this app can read": lambda p: p.write_bytes(b"not a picture"),
        "it is not square": lambda p: good.resize((512, 300)).save(p),
        "it has no transparency": lambda p: good.convert("RGB").save(p),
        "it is smaller than 128 px": lambda p: good.resize((64, 64)).save(p),
        "it is larger than 4096 px": lambda p: Image.new("RGBA", (4100, 4100), (0, 0, 0, 0)).save(p),
    }
    for why, make in cases.items():
        path = tmp_path / "orb.png"
        make(path)
        assert load_texture(path) == (None, why)
    assert load_texture(tmp_path / "missing.png") == (None, "")


def test_make_orb_writes_the_file_and_the_check_picture(tmp_path):
    source().save(tmp_path / "art.png")
    script = Path(__file__).parents[1] / "scripts" / "make_orb.py"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[1] / "src"))
    done = subprocess.run([sys.executable, str(script), str(tmp_path / "art.png"), "--circle", "430,290,150",
                           "--out", str(tmp_path / "orb.png")], env=env, capture_output=True, text=True)
    assert done.returncode == 0 and "orb-check.png" in done.stdout
    assert load_texture(tmp_path / "orb.png")[1] == "" and (tmp_path / "orb-check.png").exists()


def test_the_built_in_orb_is_a_valid_texture_and_not_flat():
    tex = builtin_texture()
    assert tex.dtype == np.float32 and tex.shape == (512, 512, 4)
    assert (tex[..., :3].max(axis=2) <= tex[..., 3] + 1e-6).all()
    assert tex[256, 256, 3] >= 0.9 and tex[3, 3, 3] == 0.0
    ball = tex[176:336, 176:336, :3].max(axis=2)
    assert ball.std() > 0.08
    assert np.array_equal(tex, builtin_texture()) and not np.array_equal(tex, builtin_texture(seed=12))


def test_the_built_in_orb_is_teal_to_violet_and_has_a_corona():
    tex = builtin_texture(side=256)
    assert tex.shape == (256, 256, 4) and 0.0 <= tex.min() and tex.max() <= 1.0
    rim = 128 / 1.62
    yy, xx = np.mgrid[0:256, 0:256]
    r = np.hypot(xx - 127.5, yy - 127.5) / rim
    corona = tex[..., 3][(r > 1.1) & (r < 1.3)]
    assert 0.02 < corona.mean() < 0.6 and corona.max() > 0.3       # wisps, not a solid ring
    assert tex[..., 3][r > 1.58].max() == 0.0                         # nothing reaches the edge
    body = tex[..., :3][r < 0.9].mean(axis=0)
    assert body[2] > body[0] and body[1] > body[0]                   # more blue and green than red
    renderer = OrbRenderer(tex)
    assert renderer.frame(1 / 30, Look()).shape == (184, 184, 4)     # the renderer takes it as it takes a picture


def test_a_damaged_picture_is_refused_in_words_not_with_a_crash(tmp_path):
    from orb_fixtures import damage_png, write_orb

    path = tmp_path / "orb.png"
    write_orb(path)
    damage_png(path)
    assert load_texture(path) == (None, "it is not a picture this app can read")


def test_a_very_large_picture_is_made_smaller_before_it_fills_the_memory(tmp_path):
    big = Image.new("RGBA", (4096, 4096), (0, 0, 0, 0))
    ImageDraw.Draw(big).ellipse([1024, 1024, 3072, 3072], fill=(30, 120, 240, 255))
    big.save(tmp_path / "orb.png")
    texture, why = load_texture(tmp_path / "orb.png")
    assert why == "" and texture.shape == (1024, 1024, 4)
    assert texture[512, 512, 3] == 1.0 and texture[5, 5, 3] == 0.0
