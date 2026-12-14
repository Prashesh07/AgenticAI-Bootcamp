"""Pick a chart for the answer's rows: a line over time, bars across categories, or none.

Rules, not a model call: free, instant and predictable. The UI (app/static/index.html chartSvg) draws
one measure, y[0], against x, with bars from zero, so the rules only pick charts it can draw well.
"""

import re
from calendar import monthrange
from datetime import date

from app.contract import Chart

MAX_BARS = 24
# Integer columns that are periods, so they can be a line's x axis (e.g. cal_month, cal_year).
TIME_NAME = re.compile(r"date|day|week|month|quarter|year|period", re.IGNORECASE)
# Text values that are dates or months: 2026-11, 2026-11-01.
ISO_PERIOD = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?$")
# Preferred measures, so "net_sales" wins over "lines" or "stores" when a query returns several.
MEASURE_NAME = re.compile(r"sales|revenue|amount|value|margin|units|qty|quantity|txns|transactions", re.IGNORECASE)
KEY_NAME = re.compile(r"(?:^|_)(?:key|id)$", re.IGNORECASE)


def pick_chart(rows: list[dict] | None, latest_sales_date: str | None = None) -> Chart | None:
    """Return a chart spec for the rows, or None when no chart would help."""
    if not rows or len(rows) < 2:
        return None
    columns = list(rows[0])
    x = _x_column(rows, columns)
    y = _y_column(rows, [c for c in columns if c != x]) if x else None
    if not x or not y:
        return None
    xs = [row[x] for row in rows]
    if _is_time(x, xs) and xs == sorted(xs):
        return Chart(type="line", x=x, y=[y], partial_last=_partial_last(xs, latest_sales_date))
    if len(rows) > MAX_BARS:
        return None
    return Chart(type="bar", x=x, y=[y])


def _x_column(rows: list[dict], columns: list[str]) -> str | None:
    """The first text column, else the first integer period column; its values must be unique."""
    text = [c for c in columns if all(isinstance(r.get(c), str) for r in rows)]
    periods = [c for c in columns if TIME_NAME.search(c) and all(_is_int(r.get(c)) for r in rows)]
    for column in text + periods:
        values = [r[column] for r in rows]
        if len(set(values)) == len(values):
            return column
    return None


def _y_column(rows: list[dict], columns: list[str]) -> str | None:
    """The best measure: numeric, never negative or missing, not a key; a sales-like name first."""
    measures = [
        c
        for c in columns
        if not KEY_NAME.search(c)
        and not (TIME_NAME.search(c) and all(_is_int(r.get(c)) for r in rows))
        and all(_is_number(r.get(c)) and r[c] >= 0 for r in rows)
        and any(r[c] for r in rows)
    ]
    return next((c for c in measures if MEASURE_NAME.search(c)), measures[0] if measures else None)


def _is_time(column: str, values: list) -> bool:
    """True for ISO dates or months as text, or integer period columns such as cal_month."""
    if all(isinstance(v, str) for v in values):
        return all(ISO_PERIOD.match(v) for v in values)
    return bool(TIME_NAME.search(column)) and all(_is_int(v) for v in values)


def _partial_last(values: list, latest_sales_date: str | None) -> bool:
    """True when the last x is a month that the latest loaded sales day falls inside but doesn't finish."""
    last = values[-1]
    if not latest_sales_date or not isinstance(last, str):
        return False
    monthly = len(last) == 7 or all(isinstance(v, str) and v.endswith("-01") for v in values)
    if not monthly:
        return False
    try:
        latest = date.fromisoformat(latest_sales_date[:10])
    except ValueError:
        return False
    same_month = last[:7] == f"{latest.year:04d}-{latest.month:02d}"
    return same_month and latest.day < monthrange(latest.year, latest.month)[1]


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
