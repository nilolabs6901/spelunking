from spelunking.speed import move_duration, path


def test_instant_is_zero_and_slow_is_slower_than_fast():
    assert move_duration(800, "instant") == 0
    assert move_duration(800, "slow") > move_duration(800, "normal") > move_duration(800, "fast") > 0


def test_duration_is_clamped():
    assert move_duration(100_000, "slow") <= 1.2


def test_unknown_speed_behaves_like_normal():
    assert move_duration(800, "warp") == move_duration(800, "normal")


def test_path_ends_on_target_and_is_monotonic():
    pts = path(0, 0, 300, 0, 0.25)
    assert pts[-1] == (300.0, 0.0) and len(pts) >= 10
    xs = [p[0] for p in pts]
    assert xs == sorted(xs)
    assert path(0, 0, 300, 0, 0) == [(300.0, 0.0)]
