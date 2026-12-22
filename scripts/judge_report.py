"""How the built-in rules do on the list of phrases.

    python3 scripts/judge_report.py [--set dev|held|all] [--misses]
    python3 scripts/judge_report.py --window [--set dev|held|all] [--misses]

Prints one line per kind and the totals. --window measures the looser rules used
in the seconds after a command, and whether a sentence with an everyday word for
a name calls it. --misses also prints the rows of the dev set the rules got
wrong; the held set is never printed row by row.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from spelunking.voice.attention import match_name  # noqa: E402
from spelunking.voice.judge import FOLLOW_UP_TO, Asked, RulesJudge, read_list, score  # noqa: E402

LIST = ROOT / "tests" / "data" / "addressing.tsv"
WINDOW_LIST = ROOT / "tests" / "data" / "window.tsv"
WINDOW_NAME = "bill"   # the everyday word the calls in that list are made with
# The apps the numbers are measured with, so they do not depend on the machine.
APPS = ("safari", "mail", "slack", "notes", "calendar", "finder", "terminal", "google chrome", "excel")


def window_report(which: str, misses: bool) -> int:
    judge = RulesJudge(APPS)

    def follows(text: str) -> bool:
        return judge.is_request(Asked(text, last_instruction=FOLLOW_UP_TO, following=True))

    def calls(text: str) -> bool:
        return match_name(text, WINDOW_NAME)[0]

    rows = [row for row in read_list(WINDOW_LIST) if which in ("all", row.set)]
    older = [row for row in read_list(LIST) if which in ("all", row.set)]
    print(f"judge: {judge.name}, set: {which}, in the seconds after a command")
    for name, label, among, asks, want in (
            ("requests", "request", rows, follows, True), ("talk", "talk", rows, follows, False),
            ("requests, older list", "request", older, follows, True), ("talk, older list", "talk", older, follows, False),
            ("calls by an everyday name", "call", rows, calls, True), ("talk with that word", "nocall", rows, calls, False)):
        asked = [row for row in among if row.label == label]
        print(f"  {name:<26} taken {sum(asks(row.text) for row in asked)} of {len(asked)}")
        for row in asked if misses else ():
            if row.set == "dev" and asks(row.text) != want:
                print(f"    {row.text}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=("dev", "held", "all"), default="all")
    parser.add_argument("--misses", action="store_true", help="also print the dev rows the rules got wrong")
    parser.add_argument("--window", action="store_true", help="measure the seconds after a command instead")
    args = parser.parse_args(argv)
    if args.window:
        return window_report(args.set, args.misses)
    rows = [row for row in read_list(LIST) if args.set in ("all", row.set)]
    judge = RulesJudge(APPS)
    print(f"judge: {judge.name}, set: {args.set}, {len(rows)} phrases")
    kinds = list(dict.fromkeys((row.label, row.kind) for row in rows))
    for label, kind in kinds:
        part = score(judge, [row for row in rows if (row.label, row.kind) == (label, kind)])
        if label == "request":
            print(f"  request {kind:<10} taken {part.taken} of {part.requests}")
        elif label == "talk":
            print(f"  talk    {kind:<10} wrongly taken {part.wrongly_taken} of {part.talk_checks} checks")
        else:
            print(f"  video   {kind:<10} taken {part.video_taken} of {part.video}")
    total = score(judge, rows)
    share = 100 * total.taken / total.requests if total.requests else 0.0
    wrong = 100 * total.wrongly_taken / total.talk_checks if total.talk_checks else 0.0
    print(f"requests taken: {total.taken} of {total.requests} ({share:.0f}%)")
    print(f"talk wrongly taken: {total.wrongly_taken} of {total.talk_checks} checks ({wrong:.1f}%)")
    print(f"video lines taken: {total.video_taken} of {total.video}")
    print(f"{total.ms:.3f} ms a phrase")
    if args.misses:
        for row in rows:
            if row.set != "dev":
                continue
            if row.label == "request":
                earlier = FOLLOW_UP_TO if row.kind == "followup" else ""
                if not judge.is_request(Asked(row.text, last_instruction=earlier)):
                    print(f"  missed  {row.kind:<10} {row.text}")
            elif row.label == "talk":
                plain = judge.is_request(Asked(row.text))
                after = judge.is_request(Asked(row.text, task_running=True, last_instruction=FOLLOW_UP_TO))
                if plain or after:
                    print(f"  WRONG   {row.kind:<10} {row.text}  (plain {plain}, after an instruction {after})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
