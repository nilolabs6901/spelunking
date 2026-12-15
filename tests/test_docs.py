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
