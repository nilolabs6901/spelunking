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


def test_new_settings_have_their_defaults(tmp_path):
    cfg = load(tmp_path / "missing.json")
    assert (cfg.orb, cfg.orb_motion, cfg.voice_addressing) == (True, "full", "name")
    assert cfg.orb_small_when_idle is True
    assert (cfg.voice_name, cfg.voice_name_spellings) == ("spelunking", "")
    assert (cfg.voice_quiet_on_calls, cfg.voice_quiet_when_playing, cfg.voice_note_seen) == (True, False, False)


def test_bad_new_settings_fall_back(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"orb_motion": "wild", "voice_addressing": "telepathy", "voice_name": "x", "orb": "yes"}')
    cfg = load(p)
    assert (cfg.orb, cfg.orb_motion, cfg.voice_addressing, cfg.voice_name) == (True, "full", "name", "spelunking")


def test_name_error_and_spellings():
    from spelunking.config import name_error, spellings

    assert name_error("Spelunking") is None and name_error("hey orb") is None
    for bad in ("x", "", "r2d2", "a" * 25):
        assert name_error(bad), bad
    assert spellings(Config(voice_name_spellings="Spelunky, spell lunking,, ")) == ("spelunky", "spell lunking")


def test_a_name_cannot_be_a_word_that_stops_or_answers_or_sound_like_one():
    from spelunking.config import name_error

    for bad in ("no", "stop", "halt", "walt", "noah", "okay", "yes", "hey", "Never mind"):
        assert name_error(bad), bad
    for fine in ("spelunking", "jarvis", "dana", "orb", "marcus", "computer"):
        assert name_error(fine) is None, fine


def test_extra_spellings_follow_the_names_rules():
    from spelunking.config import spellings

    cfg = Config(voice_name_spellings="spelunky, a, 4x4, stop, spell lunking, nah")
    assert spellings(cfg) == ("spelunky", "spell lunking")
