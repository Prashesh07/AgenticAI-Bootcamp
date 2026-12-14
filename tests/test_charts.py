"""Tests for agent/charts.py: which rows get a line, a bar chart, or none."""

import pytest

from agent.charts import pick_chart


def test_monthly_series_is_a_line_with_partial_last_month():
    rows = [
        {"year_month": "2026-09", "net_sales": 4255.4, "lines": 387},
        {"year_month": "2026-10", "net_sales": 3900.2, "lines": 366},
        {"year_month": "2026-11", "net_sales": 3683.55, "lines": 304},
    ]
    chart = pick_chart(rows, "2026-11-24")
    assert (chart.type, chart.x, chart.y, chart.partial_last) == ("line", "year_month", ["net_sales"], True)


def test_complete_last_month_is_not_partial():
    rows = [{"month": "2026-09", "net_sales": 1.0}, {"month": "2026-10", "net_sales": 2.0}]
    assert pick_chart(rows, "2026-10-31").partial_last is False
    assert pick_chart(rows, None).partial_last is False


def test_month_start_dates_count_as_months():
    rows = [{"month_start": "2026-10-01", "net_sales": 2.0}, {"month_start": "2026-11-01", "net_sales": 1.0}]
    assert pick_chart(rows, "2026-11-24").partial_last is True


def test_integer_period_column_is_a_line():
    rows = [{"cal_month": m, "net_sales": float(m * 10)} for m in range(1, 7)]
    chart = pick_chart(rows)
    assert (chart.type, chart.x, chart.y) == ("line", "cal_month", ["net_sales"])


def test_categories_are_bars_and_sales_measure_preferred():
    rows = [
        {"category": "Grocery", "lines": 900, "net_sales": 11866.05},
        {"category": "Dairy", "lines": 800, "net_sales": 10610.05},
    ]
    chart = pick_chart(rows)
    assert (chart.type, chart.x, chart.y) == ("bar", "category", ["net_sales"])


def test_unsorted_dates_are_bars_not_a_line():
    rows = [{"year_month": "2026-11", "net_sales": 2.0}, {"year_month": "2026-10", "net_sales": 3.0}]
    assert pick_chart(rows).type == "bar"


@pytest.mark.parametrize(
    "rows",
    [
        None,
        [],
        [{"region": "Central", "net_sales": 3900.2}],  # one row: the text says it all
        [{"store": "A", "chg": 469.0}, {"store": "B", "chg": -238.0}],  # negative values
        [{"region": "Central", "store": "A", "net": 1.0}, {"region": "Central", "store": "A", "net": 2.0}],  # repeated x
        [{"a": 1.0, "b": 2.0}, {"a": 3.0, "b": 4.0}],  # no label column
        [{"store": "A", "store_key": 1}, {"store": "B", "store_key": 2}],  # only a key, no measure
        [{"store": "A", "net": None}, {"store": "B", "net": 2.0}],  # missing value
        [{"store": f"S{i}", "net": 1.0} for i in range(30)],  # too many bars
    ],
)
def test_no_chart(rows):
    assert pick_chart(rows) is None


def test_line_chart_fetches_latest_date_when_claude_did_not(monkeypatch):
    import asyncio

    from agent import answer as answer_module
    from app.contract import Answer

    calls = []

    async def fake_current_date(args):
        calls.append(args)
        return {"content": [{"type": "text", "text": '{"latest_sales_date": "2026-11-24"}'}], "is_error": False}

    monkeypatch.setattr(answer_module.current_date, "handler", fake_current_date)
    turn = Answer(rows=[{"year_month": "2026-10", "net_sales": 2.0}, {"year_month": "2026-11", "net_sales": 1.0}])
    chart = asyncio.run(answer_module._chart(turn))
    assert chart.partial_last is True and len(calls) == 1
    # A bar chart never needs the date, so nothing is fetched.
    turn.rows = [{"category": "A", "net_sales": 2.0}, {"category": "B", "net_sales": 1.0}]
    assert asyncio.run(answer_module._chart(turn)).type == "bar" and len(calls) == 1
