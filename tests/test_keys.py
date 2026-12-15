import pytest

from spelunking.keys import KeyCombo, chunk_text, key_for_keycode, keycode_for, parse_combo


def test_parse_combo_normalizes_modifiers_and_aliases():
    assert parse_combo("Cmd+Shift+S") == KeyCombo(frozenset({"cmd", "shift"}), "s")
    assert parse_combo("command+option+esc") == KeyCombo(frozenset({"cmd", "alt"}), "escape")
    assert parse_combo("super+Enter").key == "return"
    assert parse_combo("Return") == KeyCombo(frozenset(), "return")
    assert parse_combo("ctrl+alt+space") == KeyCombo(frozenset({"ctrl", "alt"}), "space")


def test_parse_combo_accepts_plus_and_minus_keys():
    assert parse_combo("cmd+plus").key == "="
    assert parse_combo("cmd+-").key == "-"
    assert parse_combo("cmd+=").key == "="


def test_parse_combo_rejects_unknown_and_empty():
    for bad in ("", "cmd+", "cmd+notakey", "shift+ctrl"):
        with pytest.raises(ValueError):
            parse_combo(bad)


def test_keycodes_for_common_keys():
    assert keycode_for("a") == 0 and keycode_for("return") == 36
    assert keycode_for("escape") == 53 and keycode_for("space") == 49
    assert keycode_for("left") == 123 and keycode_for("f5") == 96
    assert key_for_keycode(53) == "escape" and key_for_keycode(999) is None


def test_keycode_for_unknown_key_raises_value_error():
    with pytest.raises(ValueError):
        keycode_for("notakey")


def test_chunk_text_keeps_surrogate_pairs_and_splits_control_chars():
    chunks = chunk_text("ab\ncd\té \U0001F600" + "x" * 30, limit=20)
    assert ("key", "return") in chunks and ("key", "tab") in chunks
    assert "".join(s for kind, s in chunks if kind == "text") == "abcdé \U0001F600" + "x" * 30
    for kind, s in chunks:
        if kind == "text":
            assert len(s.encode("utf-16-le")) // 2 <= 20
            s.encode("utf-16-le").decode("utf-16-le")  # no lone surrogate


def test_chunk_text_never_splits_an_emoji_at_the_limit():
    text = "a" * 19 + "\U0001F600" + "b"
    chunks = chunk_text(text, limit=20)
    assert [s for _, s in chunks] == ["a" * 19, "\U0001F600b"]


def test_chunk_text_normalizes_crlf_to_one_return():
    assert chunk_text("a\r\nb") == [("text", "a"), ("key", "return"), ("text", "b")]
