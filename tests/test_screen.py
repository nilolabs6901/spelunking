import io

from PIL import Image

from spelunking.geometry import ScreenGeometry
from spelunking.screen import FakeScreen, encode, fit_size


def test_fit_size_shrinks_to_fit_and_keeps_aspect():
    assert fit_size(2560, 1440, 1280, 720) == (1280, 720)
    w, h = fit_size(3000, 1000, 1280, 720)
    assert w == 1280 and abs(w / h - 3.0) < 0.02


def test_fit_size_upscales_small_regions_at_most_two_times():
    assert fit_size(100, 50, 1280, 720) == (200, 100)
    assert fit_size(900, 500, 1280, 720) == (1280, 711)


def test_encode_jpeg_and_png_round_trip():
    img = Image.new("RGB", (64, 32), (10, 200, 30))
    data, mime = encode(img, "jpeg", 85)
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (64, 32)
    data, mime = encode(img, "png", 85)
    assert mime == "image/png" and Image.open(io.BytesIO(data)).format == "PNG"


def test_encode_drops_alpha_for_jpeg():
    img = Image.new("RGBA", (8, 8), (10, 200, 30, 128))
    data, mime = encode(img, "jpeg", 85)
    assert Image.open(io.BytesIO(data)).mode == "RGB"


def test_fake_screen_captures_at_model_size_and_counts():
    geo = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    screen = FakeScreen(geo)
    shot = screen.capture()
    assert (shot.width, shot.height) == (1280, 720) and screen.captures == 1
    assert Image.open(io.BytesIO(shot.data)).size == (1280, 720)
    region = screen.capture_region((0, 0, 300, 150))
    assert (region.width, region.height) == (600, 300)
