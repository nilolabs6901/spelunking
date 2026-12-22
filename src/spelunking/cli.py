"""The `spelunking` command.

`main(policy=...)` is also how another program starts the app with its own
sign-in policy (see `policy.py`). Without one, nothing about sign-in is blocked.
`main` is the only place that chooses that default. Everything it calls must be
handed the policy, and fails without it.
"""

from __future__ import annotations

import argparse
import sys

from . import __version__, check
from .config import Config, load
from .policy import OpenPolicy, SignInPolicy


def run_app(config: Config, demo: bool, policy: SignInPolicy) -> int:
    from .app import SpelunkingApp

    return SpelunkingApp(config, demo=demo, policy=policy).run()


def run_once(config: Config, text: str, policy: SignInPolicy) -> int:
    from .headless import main as headless_main

    return headless_main(config, text, policy)


def run_selftest(config: Config) -> int:
    from .selftest import main as selftest_main

    return selftest_main(config)


def run_listen_test(config: Config) -> int:
    # Looked up through the module each time, so a test can stand in for it.
    from .voice import listen_test

    return listen_test.main(config)


def main(argv: list[str] | None = None, *, policy: SignInPolicy | None = None) -> int:
    if policy is None:
        policy = OpenPolicy()
    parser = argparse.ArgumentParser(
        prog="spelunking",
        description="A command bar that lets Claude see your screen and work the mouse and keyboard "
                    "while you steer.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="report whether everything Spelunking needs is in place, then exit")
    mode.add_argument("--demo", action="store_true",
                      help="tour the interface with a stand-in screen and mouse; touches nothing, uses no Claude usage")
    mode.add_argument("--selftest", action="store_true",
                      help="live check: moves the pointer in a small square and watches for your input")
    mode.add_argument("--once", metavar="TEXT",
                      help="run one instruction without the bar and print what happens")
    mode.add_argument("--listen-test", action="store_true",
                      help="listen and print what would be taken; starts no Claude session and writes nothing")
    mode.add_argument("--version", action="store_true", help="print the version and exit")
    args = parser.parse_args(argv)

    if args.version:
        print(f"spelunking {__version__}")
        return 0
    config = load()
    if args.check:
        results = check.run_checks(config, policy=policy)
        print(check.format_report(results))
        return check.exit_code(results)
    if args.selftest:
        return run_selftest(config)
    if args.listen_test:
        return run_listen_test(config)
    if args.once is not None:
        text = args.once.strip()
        if not text:
            print("spelunking: --once needs an instruction, for example: spelunking --once \"open Safari\"",
                  file=sys.stderr)
            return 2
        return run_once(config, text, policy=policy)
    return run_app(config, demo=args.demo, policy=policy)
