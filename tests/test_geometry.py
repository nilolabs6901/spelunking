from spelunking.geometry import ScreenGeometry


def test_fit_1080p_gives_1280x720():
    g = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    assert (g.model_w, g.model_h) == (1280, 720)


def test_fit_never_upscales():
    g = ScreenGeometry.fit(1024, 768, 1024, 768)
    assert (g.model_w, g.model_h) == (1024, 768)


def test_fit_retina_uses_logical_size_for_scale():
    g = ScreenGeometry.fit(1512, 982, 3024, 1964)
    assert g.model_w <= 1280 and g.model_w * g.model_h <= 1_000_000
    assert abs(g.model_w / g.model_h - 1512 / 982) < 0.01


def test_round_trip_center_and_corners():
    g = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    assert g.to_logical(640, 360) == (960.0, 540.0)
    assert g.to_model(960, 540) == (640, 360)
    x, y = g.to_logical(1279, 719)
    assert x < 1920 and y < 1080


def test_contains_rejects_out_of_bounds():
    g = ScreenGeometry.fit(1920, 1080, 1920, 1080)
    assert g.contains(0, 0) and g.contains(1279, 719)
    assert not g.contains(1280, 10) and not g.contains(-1, 5) and not g.contains(5000, 10)


def test_region_to_pixels_orders_clamps_and_keeps_minimum_size():
    g = ScreenGeometry.fit(1512, 982, 3024, 1964)
    x0, y0, x1, y1 = g.region_to_pixels(400, 300, 100, 200)
    assert x0 < x1 and y0 < y1 and x1 <= 3024 and y1 <= 1964
    a = g.region_to_pixels(10, 10, 10, 10)
    assert a[2] - a[0] >= 16 and a[3] - a[1] >= 16
