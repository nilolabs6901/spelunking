"""What a task used: the figures Claude Code reports, and the line the bar shows.

The dollar figure is Claude Code's own estimate at API prices. Whether anyone is
billed that amount depends on the sign-in, which is what the label says.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TaskUsage:
    cost_usd: float | None  # Claude Code's estimate for this task; None when it gave none
    tokens: int  # input, cache and output tokens of this task
    label: str  # who pays, from the sign-in policy


def format_usd(amount: float) -> str:
    """A dollar amount short enough for the bar: three decimals below ten cents."""
    if amount < 0.0005:
        return "under $0.001"
    if amount < 0.10:
        return f"${amount:.3f}"
    return f"${amount:.2f}"


class UsageMeter:
    """Adds up the tasks since launch. Used from one thread."""

    def __init__(self) -> None:
        self.tasks = 0
        self.total_usd = 0.0
        self._last: TaskUsage | None = None

    def add(self, usage: TaskUsage) -> None:
        self.tasks += 1
        if usage.cost_usd is not None:
            self.total_usd += usage.cost_usd
        self._last = usage

    def text(self) -> str:
        """The line for the bar. "" when there is nothing to say yet."""
        last = self._last
        if last is None:
            return ""
        if last.cost_usd is not None:
            cost = format_usd(last.cost_usd)
            about = "" if cost.startswith("under") else "about "
            return (f"Last task {about}{cost} · "
                    f"{format_usd(self.total_usd)} since launch · {last.label}")
        if last.tokens <= 0:
            return ""  # Claude Code gave no figures for it at all
        return f"Last task {last.tokens:,} tokens · {last.label}"

    def log_line(self) -> str:
        """The same figures for the log: numbers only."""
        last = self._last
        if last is None:
            return "usage tasks=0"
        cost = "unknown" if last.cost_usd is None else f"{last.cost_usd:.4f}"
        return f"usage task_usd={cost} tokens={last.tokens} total_usd={self.total_usd:.4f} tasks={self.tasks}"
