from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CLAUDE.md")


def test_docs_exist_and_use_no_em_dash():
    for name in DOCS:
        assert "\u2014" not in (ROOT / name).read_text(encoding="utf-8"), name


def test_readme_says_how_to_sign_in_and_who_it_is_not():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in ("ANTHROPIC_API_KEY", "is an independent project", "is not affiliated with",
                   "https://code.claude.com/docs/en/agent-sdk/overview",
                   "https://code.claude.com/docs/en/legal-and-compliance", "Esc twice", "MIT"):
        assert needle in readme, needle


def test_license_is_mit():
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")


def test_contributing_names_what_must_never_run_unattended():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for needle in ("AXIsProcessTrusted", "event tap", "--selftest", "forbid_real_sessions",
                   "A stop always wins", "Sign-in is Claude Code's business"):
        assert needle in text, needle
    assert "CONTRIBUTING.md" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")


def test_the_documents_do_not_promise_more_than_the_code_does():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    # Sentences a review found to say more than the code does.
    for claim in ("never types passwords", "never sees a credential", "You can always stop it",
                  "from anywhere"):
        assert claim not in readme + security, claim
    # What is said in their place.
    for needle in ("never asks for a credential", "apiKeyHelper", "billed as extra usage",
                   "whoever says it", "--once` checks", "open an app or an address",
                   "Claude Code did not stop when asked", "Claude Code was not found"):
        assert needle in readme, needle
    for needle in ("Secure Keyboard Entry", "whoever says it", "--once` only checks",
                   "open an app or an address", "five seconds"):
        assert needle in security, needle


def test_contributing_names_the_rules_added_after_the_review():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for needle in ("policy.required", "stop_finished", "_give_up", "is_plain_no",
                   "never the copy inside the Agent SDK", "test_mac_tests_static.py"):
        assert needle in text, needle


def test_the_documents_cover_the_orb_and_who_the_microphone_answers_to():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for needle in ("~/.spelunking/orb.png", "make_orb.py", "Name only", "Everything", "--listen-test",
                   "cannot tell voices apart", "never leaves your Mac", "Reduce motion",
                   "a click or the name"):
        assert needle in readme, needle
    for needle in ("cannot tell voices apart", "says the name", "a video"):
        assert needle in security, needle
    for needle in ("exclude_ids", "never logged", "A model's guess never approves"):
        assert needle in contributing, needle
    assert "Smart" in readme and "built-in rules" in readme


def test_the_listen_test_is_on_the_list_of_things_never_started_unattended():
    for name in ("CONTRIBUTING.md", "CLAUDE.md"):
        assert "--listen-test" in (ROOT / name).read_text(encoding="utf-8"), name


def test_the_readme_gives_the_version_it_describes_and_the_numbers_that_were_measured():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in ("0.3.0", "31 of 36", "2 of 112", "voice_quiet_when_playing", "macOS 14.2"):
        assert needle in readme, needle


def test_the_documents_say_what_the_second_review_found():
    def flat(name):
        return " ".join((ROOT / name).read_text(encoding="utf-8").split())   # however the lines are wrapped

    readme, security, contributing = flat("README.md"), flat("SECURITY.md"), flat("CONTRIBUTING.md")
    # Smart is not presented as proven, and the name's rough edges are said out loud.
    for needle in ("Smart is experimental", "not a blind test", "10 of 50", "took only 19",
                   '"I love spelunking" are left alone', "whoever says it", "closes the eight seconds",
                   "Only the ball takes clicks", "or the file is damaged", "960,540,380"):
        assert needle in readme, needle
    for needle in ("which is experimental", "merely ends with it", "can be its yes"):
        assert needle in security, needle
    for needle in ("_drop_waiting", "reserved_name", "Heard.started", "_watch_orb", "JUDGE_LINE"):
        assert needle in contributing, needle
    # What the seconds after a command let through, how that was measured, and the small orb.
    for needle in ("has to sound like a command", "19 of 20", "window.tsv", "three minutes",
                   "one short answer", "rests at a little under half its size"):
        assert needle in readme, needle
    assert "Anything else said near the Mac in those" not in readme
    for needle in ("read as one to built-in word rules", "one short answer"):
        assert needle in security, needle
    for needle in ("FOLLOW_LIMIT_S", "window.tsv", "OrbWindow._drawn"):
        assert needle in contributing, needle
    # The example circle is a made-up one, not the numbers of anyone's picture.
    assert "1344" not in readme + (ROOT / "scripts" / "make_orb.py").read_text(encoding="utf-8")
