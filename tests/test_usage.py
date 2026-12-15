import pytest

from spelunking.usage import TaskUsage, UsageMeter, format_usd


@pytest.mark.parametrize("amount, shown", [
    (0.0, "under $0.001"), (0.0004, "under $0.001"), (0.0021557, "$0.002"), (0.0326, "$0.033"),
    (0.0996, "$0.100"), (0.44, "$0.44"), (12.3, "$12.30"),
])
def test_format_usd(amount, shown):
    assert format_usd(amount) == shown


def test_meter_shows_the_last_task_the_total_and_who_pays():
    meter = UsageMeter()
    assert meter.text() == "" and meter.tasks == 0
    meter.add(TaskUsage(0.0021557, 6100, "billed to your API account"))
    assert meter.text() == "Last task about $0.002 · $0.002 since launch · billed to your API account"
    meter.add(TaskUsage(0.0326, 41000, "uses your plan's limits"))
    assert meter.text() == "Last task about $0.033 · $0.035 since launch · uses your plan's limits"
    assert meter.tasks == 2 and meter.log_line() == "usage task_usd=0.0326 tokens=41000 total_usd=0.0348 tasks=2"
    assert "\u2014" not in meter.text()


def test_meter_shows_tokens_when_claude_code_gave_no_cost():
    meter = UsageMeter()
    meter.add(TaskUsage(None, 6100, "estimate at API prices"))
    assert meter.text() == "Last task 6,100 tokens · estimate at API prices"
    assert meter.total_usd == 0.0 and "task_usd=unknown" in meter.log_line()


def test_a_task_without_a_cost_leaves_the_running_total_alone():
    meter = UsageMeter()
    meter.add(TaskUsage(0.25, 9000, "x"))
    meter.add(TaskUsage(None, 1234567, "x"))
    assert meter.text() == "Last task 1,234,567 tokens · x"
    assert meter.total_usd == 0.25 and meter.tasks == 2
    assert meter.log_line() == "usage task_usd=unknown tokens=1234567 total_usd=0.2500 tasks=2"


def test_the_log_line_holds_numbers_only():
    meter = UsageMeter()
    meter.add(TaskUsage(0.002, 6100, "billed to your API account"))
    assert meter.log_line() == "usage task_usd=0.0020 tokens=6100 total_usd=0.0020 tasks=1"


def test_a_task_claude_code_gave_no_figures_for_shows_nothing():
    meter = UsageMeter()
    assert meter.log_line() == "usage tasks=0"
    meter.add(TaskUsage(None, 0, "x"))
    assert meter.text() == "" and meter.tasks == 1
    assert meter.log_line() == "usage task_usd=unknown tokens=0 total_usd=0.0000 tasks=1"


def test_a_task_that_cost_almost_nothing_reads_naturally():
    meter = UsageMeter()
    meter.add(TaskUsage(0.0002, 900, "label"))
    assert meter.text() == "Last task under $0.001 · under $0.001 since launch · label"
