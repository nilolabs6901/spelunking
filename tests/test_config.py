from spelunking.config import Config, home, load, save


def test_defaults(tmp_path):
    cfg = load(tmp_path / "missing.json")
    assert cfg.hotkey == "ctrl+alt+space" and cfg.model_tier == "fast"
    assert cfg.model == "claude-haiku-5-5" and cfg.mouse_speed == "normal"
    assert cfg.voice_on_start is False and cfg.idle_resume_s == 1.5


def test_round_trip_and_unknown_keys_ignored(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"mouse_speed": "slow", "model_tier": "smart", "bogus": 1}')
    cfg = load(p)
    assert cfg.mouse_speed == "slow" and cfg.model == "claude-sonnet-5-5"
    cfg.custom_instructions = "Use Chrome."
    save(cfg, p)
    assert load(p).custom_instructions == "Use Chrome."


def test_invalid_values_fall_back_to_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"mouse_speed": "warp", "hotkey": "cmd+", "model_tier": 7}')
    cfg = load(p)
    assert cfg.mouse_speed == "normal" and cfg.hotkey == "ctrl+alt+space" and cfg.model_tier == "fast"


def test_corrupt_file_gives_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not json")
    assert load(p).mouse_speed == "normal"


def test_home_honors_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SPELUNKING_HOME", str(tmp_path / "rc"))
    assert home() == tmp_path / "rc"


def test_home_is_a_hidden_folder_named_after_the_app(monkeypatch):
    from pathlib import Path

    monkeypatch.delenv("SPELUNKING_HOME", raising=False)
    assert home() == Path.home() / ".spelunking"


def test_save_creates_parent_directory(tmp_path):
    p = tmp_path / "nested" / "config.json"
    save(Config(), p)
    assert load(p).hotkey == "ctrl+alt+space"


def test_hotkey_needs_ctrl_alt_or_cmd(tmp_path):
    p = tmp_path / "config.json"
    for bad in ("shift+a", "fn+a", "fn+shift+space"):
        p.write_text('{"hotkey": "%s"}' % bad)
        assert load(p).hotkey == "ctrl+alt+space", bad
    p.write_text('{"hotkey": "cmd+shift+k"}')
    assert load(p).hotkey == "cmd+shift+k"


def test_hotkey_error_explains_what_is_wrong():
    from spelunking.config import hotkey_error

    assert hotkey_error("cmd+shift+k") is None
    assert "ctrl, alt or cmd" in hotkey_error("shift+a")
    assert hotkey_error("cmd+")
    assert hotkey_error("")


def test_show_usage_defaults_to_on_and_can_be_switched_off_in_the_file(tmp_path):
    assert Config().show_usage is True and load(tmp_path / "missing.json").show_usage is True
    p = tmp_path / "config.json"
    p.write_text('{"show_usage": false}')
    assert load(p).show_usage is False
    p.write_text('{"show_usage": "no"}')
    assert load(p).show_usage is True
    p.write_text('{"show_usage": 0}')
    assert load(p).show_usage is True
