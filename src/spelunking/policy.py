"""The sign-in policy: which sign-in a Claude session may run on, and who pays.

The app never signs anyone in and never sees a credential. It starts Claude
Code, and Claude Code uses whatever sign-in its user set up. A policy is asked
at four moments (before a session starts, at each turn's first message, at each
usage-limit notice, and by `--check`) and may refuse. The policy that ships,
`OpenPolicy`, blocks nothing and only reports. Someone who embeds the app can
pass their own to `cli.main(policy=...)`. That is the only place a default is
chosen: below it a policy is always required (see `required`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Mapping, MutableMapping, NamedTuple, Protocol

from .claude_cli import auth_status

if TYPE_CHECKING:
    from claude_agent_sdk.types import RateLimitInfo

KEY_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
PROVIDER_PREFIX = "CLAUDE_CODE_USE_"
FIRST_PARTY = "firstParty"

LABEL_API = "billed to your API account"
LABEL_PLAN = "uses your plan's limits"
LABEL_UNKNOWN = "estimate at API prices"
LABEL_EXTRA = "billed as extra usage"


class SignInRefused(RuntimeError):
    """A sign-in policy will not let this session start, or go on."""


class CheckLine(NamedTuple):
    """One line of `--check`. `warn` marks a note that is not a failure."""

    name: str
    ok: bool
    detail: str
    warn: bool = False


class SignInPolicy(Protocol):
    def before_start(self, environ: MutableMapping[str, str], cli_path: str | None,
                     log: Callable[[str], None]) -> None:
        """Called before Claude Code is started. Raise SignInRefused to refuse."""

    def on_init(self, init_data: dict) -> None:
        """Called with the first message of each turn. Raise SignInRefused to end the session."""

    def on_rate_limit(self, info: "RateLimitInfo") -> str | None:
        """Called with each usage-limit notice. Return a text to end the session with it."""

    def billing_label(self) -> str:
        """A few words for the usage meter about who pays for the session."""

    def check(self, environ: Mapping[str, str], cli_path: str | None) -> list[CheckLine]:
        """The sign-in lines of `--check`."""


def required(policy: SignInPolicy | None) -> SignInPolicy:
    """The policy, or a TypeError when there is none.

    Only `cli.main` chooses a default. Everything below it is handed a policy
    and checks it with this: code that lost its policy on the way must fail,
    not carry on with the open one and without the checks its caller asked for.
    """
    if policy is None:
        raise TypeError("a sign-in policy is required here; only cli.main chooses a default")
    return policy


class OpenPolicy:
    """Blocks nothing. Reports which sign-in Claude Code is using."""

    def __init__(self, auth_check: Callable[[str | None], dict | None] | None = None) -> None:
        self._auth_check = auth_check
        self._auth: dict | None = None
        self._key_source: str | None = None
        # Claude Code said it is using paid extra usage. That is about the
        # account, not one session, so it is kept until a notice says otherwise.
        self._extra_usage = False

    def _read_auth(self, cli_path: str | None) -> dict | None:
        return (self._auth_check or auth_status)(cli_path)

    def before_start(self, environ: MutableMapping[str, str], cli_path: str | None,
                     log: Callable[[str], None]) -> None:
        self._key_source = None
        self._auth = self._read_auth(cli_path)

    def on_init(self, init_data: dict) -> None:
        self._key_source = (init_data or {}).get("apiKeySource")

    def on_rate_limit(self, info: "RateLimitInfo") -> str | None:
        using = (info.raw or {}).get("isUsingOverage")
        if info.rate_limit_type == "overage" or using is True:
            self._extra_usage = True
        elif using is False:
            self._extra_usage = False
        return None  # it reports, it never ends a session

    def billing_label(self) -> str:
        source = self._key_source
        if isinstance(source, str) and source != "none":
            return LABEL_API
        if self._extra_usage:
            return LABEL_EXTRA
        if source == "none" and _on_a_plan(self._auth):
            return LABEL_PLAN
        return LABEL_UNKNOWN

    def check(self, environ: Mapping[str, str], cli_path: str | None) -> list[CheckLine]:
        if not cli_path:
            return [CheckLine("Sign-in", False, "Cannot be checked until Claude Code is installed.")]
        for name in KEY_ENV:
            if environ.get(name):
                return [CheckLine(
                    "Sign-in", True, f"{name} is set in this shell. Tasks are billed to that API account.")]
        switches = sorted(name for name in environ if name.startswith(PROVIDER_PREFIX))
        if switches:
            return [CheckLine(
                "Sign-in", True,
                f"Claude Code is set to use another provider ({', '.join(switches)}). "
                "Billing follows that provider.", True)]
        auth = self._read_auth(cli_path) or {}
        if auth.get("loggedIn") and auth.get("authMethod") == "claude.ai":
            plan = auth.get("subscriptionType") or "Claude"
            return [CheckLine(
                "Sign-in", True,
                f"Claude Code is signed in with a {plan} plan. Anthropic asks third-party tools "
                "to use an API key. See Sign-in in the README.", True)]
        if auth.get("loggedIn"):
            return [CheckLine("Sign-in", True, f"Claude Code is signed in ({auth.get('authMethod')}).")]
        return [CheckLine(
            "Sign-in", False,
            "Claude Code is not signed in. Set ANTHROPIC_API_KEY to an Anthropic API key "
            "in the shell you start Spelunking from.")]


def _on_a_plan(auth: dict | None) -> bool:
    auth = auth or {}
    return bool(
        auth.get("loggedIn") and auth.get("authMethod") == "claude.ai"
        and auth.get("apiProvider") in (None, FIRST_PARTY)
    )
