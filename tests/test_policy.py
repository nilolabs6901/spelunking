import pytest
from claude_agent_sdk.types import RateLimitInfo

from spelunking.policy import (
    LABEL_API, LABEL_EXTRA, LABEL_PLAN, LABEL_UNKNOWN, CheckLine, OpenPolicy, required,
)

PLAN = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}
ENV = {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "sk-x", "CLAUDE_CODE_USE_BEDROCK": "1"}


def started(auth, source):
    policy = OpenPolicy(auth_check=lambda cli: auth)
    env = dict(ENV)
    policy.before_start(env, "/x/claude", lambda line: None)
    policy.on_init({"apiKeySource": source})
    return policy, env


def test_open_policy_leaves_the_environment_alone_and_never_stops_a_session():
    policy, env = started(None, "ANTHROPIC_API_KEY")
    assert env == ENV
    assert policy.on_rate_limit(RateLimitInfo(status="rejected", rate_limit_type="overage")) is None


def test_open_policy_labels_who_pays():
    assert started(PLAN, "ANTHROPIC_API_KEY")[0].billing_label() == LABEL_API
    assert started(PLAN, "none")[0].billing_label() == LABEL_PLAN
    assert started(None, "none")[0].billing_label() == LABEL_UNKNOWN
    assert started({**PLAN, "apiProvider": "bedrock"}, "none")[0].billing_label() == LABEL_UNKNOWN
    assert OpenPolicy(auth_check=lambda cli: PLAN).billing_label() == LABEL_UNKNOWN


def test_a_new_session_forgets_the_key_source_of_the_one_before():
    policy, _ = started(PLAN, "ANTHROPIC_API_KEY")
    policy.before_start({}, "/x/claude", lambda line: None)
    assert policy.billing_label() == LABEL_UNKNOWN


def test_open_policy_check_names_the_sign_in_without_showing_a_key():
    def line(env, auth, cli="/x/claude"):
        (only,) = OpenPolicy(auth_check=lambda path: auth).check(env, cli)
        assert isinstance(only, CheckLine) and only.name == "Sign-in"
        return only

    key = line({"ANTHROPIC_API_KEY": "sk-secret"}, PLAN)
    assert key.ok and not key.warn and "ANTHROPIC_API_KEY" in key.detail and "sk-secret" not in key.detail
    plan = line({}, PLAN)
    assert plan.ok and plan.warn and "max" in plan.detail and "API key" in plan.detail
    assert line({"CLAUDE_CODE_USE_BEDROCK": "1"}, None).warn
    assert line({}, {"loggedIn": True, "authMethod": "console"}).ok
    nothing = line({}, {"loggedIn": False})
    assert not nothing.ok and "ANTHROPIC_API_KEY" in nothing.detail
    assert not line({}, None).ok
    assert not line({}, PLAN, cli=None).ok


def test_the_labels_and_check_lines_have_no_em_dash():
    lines = [LABEL_API, LABEL_PLAN, LABEL_UNKNOWN]
    for env, auth in (({"ANTHROPIC_API_KEY": "k"}, None), ({}, PLAN), ({}, None)):
        lines += [line.detail for line in OpenPolicy(auth_check=lambda path: auth).check(env, "/x/claude")]
    assert not any("\u2014" in line for line in lines)


def test_code_that_needs_a_policy_fails_without_one():
    # Only the command chooses a default. Anything below it that lost its policy
    # on the way must fail, not carry on with the open one.
    policy = OpenPolicy()
    assert required(policy) is policy
    with pytest.raises(TypeError, match="sign-in policy"):
        required(None)


def extra(**raw):
    return RateLimitInfo(status="allowed", rate_limit_type="overage", raw=raw)


def test_open_policy_says_so_once_claude_code_reports_paid_extra_usage():
    policy, _ = started(PLAN, "none")
    assert policy.billing_label() == LABEL_PLAN
    assert policy.on_rate_limit(extra()) is None, "it reports, it never ends a session"
    assert policy.billing_label() == LABEL_EXTRA
    # Reported for another limit, but with the same flag Claude Code sets.
    policy, _ = started(PLAN, "none")
    policy.on_rate_limit(RateLimitInfo(status="allowed", rate_limit_type="five_hour", raw={"isUsingOverage": True}))
    assert policy.billing_label() == LABEL_EXTRA
    # Not knowing how Claude Code is signed in does not hide what it reported.
    policy, _ = started(None, "none")
    policy.on_rate_limit(extra())
    assert policy.billing_label() == LABEL_EXTRA


def test_an_api_key_still_names_the_api_account_whatever_the_limits_say():
    policy, _ = started(PLAN, "ANTHROPIC_API_KEY")
    policy.on_rate_limit(extra())
    assert policy.billing_label() == LABEL_API


def test_paid_extra_usage_is_remembered_until_claude_code_says_it_is_over():
    policy, _ = started(PLAN, "none")
    policy.on_rate_limit(extra())
    # A notice that does not say either way changes nothing, and neither does a new session.
    policy.on_rate_limit(RateLimitInfo(status="allowed_warning", rate_limit_type="seven_day", utilization=0.9))
    policy.before_start({}, "/x/claude", lambda line: None)
    policy.on_init({"apiKeySource": "none"})
    assert policy.billing_label() == LABEL_EXTRA
    policy.on_rate_limit(RateLimitInfo(status="allowed", rate_limit_type="five_hour", raw={"isUsingOverage": False}))
    assert policy.billing_label() == LABEL_PLAN
