# Charts: how the agent picks one

The agent now fills `Answer.chart`, so the UI can draw a line or bar chart above the rows table.
This note explains where the chart comes from, the rules that pick it, and its limits.

Last updated: 2026-12-14. Related: [request-cycle.md](request-cycle.md) (where this runs in the cycle).

---

## 1. What already existed, and what was added

| Piece | Where | Status |
|---|---|---|
| `Chart` model: `type` (`"bar"` / `"line"`), `x`, `y: list[str]`, `partial_last` | `app/contract.py` | already there, **unchanged** |
| `Answer.chart: Chart \| None` | `app/contract.py` | already there, **unchanged** |
| Drawing: `chartSvg(rows, spec, width)` and the chart card in `draw()` | `app/static/index.html` | already there, **unchanged** |
| **Choosing the chart**: `pick_chart(rows, latest_sales_date)` | `agent/charts.py` | **new** |
| **Setting it on the answer**: `_chart(turn)`, `_latest_sales_date(turn)` | `agent/answer.py` | **new** |
| Tests | `tests/test_charts.py` | **new** (16 tests) |

Before this, the agent never set `turn.chart`, so no chart ever appeared. Everything new is in the
`agent` module; nothing in `app/` changed.

---

## 2. Where it runs in the request cycle

```
answer()  (agent/answer.py)
  … question guard, agent loop, tool calls …
  _record_query()  → turn.rows = rows of the LAST successful run_sql (already masked)
  │
  ResultMessage arrives (the agent has finished)
  ├─ _add_usage(turn, message)
  ├─ turn.chart = await _chart(turn)
  │     ├─ latest = _latest_sales_date(turn)        from Claude's current_date step, if any
  │     ├─ chart  = pick_chart(turn.rows, latest)   agent/charts.py
  │     └─ line chart and latest unknown?
  │           → current_date.handler({})            one small Snowflake query
  │           → chart = pick_chart(turn.rows, latest)  (now partial_last can be set)
  └─ turn.text = message.result
  yield turn  →  server  →  browser: draw() shows the chart card when done, rows and chart are all set
```

The chart is chosen **once, at the end**, from the same rows the table shows.

---

## 3. Why rules and not Claude

| | Rules (chosen) | Asking Claude |
|---|---|---|
| Cost | $0 | an extra turn per answer |
| Speed | instant | a few seconds |
| Predictable | same rows → same chart; easy to test | can vary between runs |
| Knows intent | no: only sees the rows | yes |

The UI can only draw **one measure** against **one x column**, with bars starting at zero, so the
choice is small enough for rules to handle well.

---

## 4. The rules in `pick_chart(rows, latest_sales_date)`

### Step 1: is there anything to chart?
No chart if `rows` is empty or has **only one row** (a single figure is clearer as text).

### Step 2: pick the x column: `_x_column(rows, columns)`
In column order, the first column that is:
1. **text** in every row (e.g. `category`, `region`, `year_month` as `"2026-11"`), or else
2. an **integer period column**: name matches `TIME_NAME` (`date|day|week|month|quarter|year|period`)
   and every value is an integer (e.g. `cal_month`, `cal_year`),

**and whose values are all different.** Repeated x values (e.g. rows by region *and* store) mean the
rows are two-dimensional, which one chart can't show, so the column is skipped.

### Step 3: pick the y column: `_y_column(rows, columns)`
Candidates are the other columns that are:
- numbers (`int`/`float`, not `bool`) in **every** row, with **no `None`**;
- **never negative** (the UI draws bars from zero; a change column with minus values would draw wrong);
- not all zero;
- not a key or id (`KEY_NAME`: ends in `key` or `id`, e.g. `store_key`);
- not an integer period column (so `cal_year` isn't charted as a measure).

Among them, the first whose name matches `MEASURE_NAME`
(`sales|revenue|amount|value|margin|units|qty|quantity|txns|transactions`) wins; otherwise the first
candidate. So for rows `{year_month, net_sales, lines, days}` the chart shows `net_sales`, not `lines`.

### Step 4: line or bar
| Condition | Result |
|---|---|
| x is a **time** column (`_is_time`) **and** the rows are in ascending x order | **line** |
| otherwise, and there are **≤ 24 rows** (`MAX_BARS`) | **bar** |
| otherwise | **no chart** (too many bars to read) |

`_is_time(column, values)` is true when:
- every value is text in ISO form `YYYY-MM` or `YYYY-MM-DD` (`ISO_PERIOD`), or
- the column is an integer period column (see step 2).

Unsorted dates (e.g. months ranked by sales) become **bars**: a line that jumps back in time would
mislead.

### Step 5: is the last point incomplete? `_partial_last(values, latest_sales_date)`
Only for line charts. `partial_last = True` when **all** of these hold:
- the latest loaded sales day is known (e.g. `"2026-11-24"`);
- the series is **monthly**: values are `YYYY-MM`, or all `YYYY-MM-01` dates;
- the last x value is the month of the latest sales day (`2026-11`);
- that day is **not** the last day of its month (24 < 30).

The UI then draws the last segment dashed, the last point hollow, and adds
"· last month not complete yet" to the chart title.

**Where the latest sales day comes from** (`_latest_sales_date(turn)`): the result of Claude's
`current_date` step in this turn. If Claude didn't call it, `_chart` calls the same tool itself
(`current_date.handler({})`), **only for line charts**, so bar charts never cost an extra query.

---

## 5. Examples (from live runs)

| Question | Rows (last query) | Chart |
|---|---|---|
| Net sales by month in 2026 | 11 rows: `year_month` `"2026-01"`…`"2026-11"`, `net_sales`, `days` | **line**, x `year_month`, y `net_sales`, **partial_last = True** (data to 24 Nov) |
| Top 5 categories by net sales this year | 5 rows: `category`, `net_sales`, `contrib` | **bar**, x `category`, y `net_sales` |
| What were net sales last month? | 1 row: `net_sales`, `lines`, `first_day`, `last_day` | **none** (one row) |

More cases from `tests/test_charts.py`:

| Rows | Chart | Why |
|---|---|---|
| `cal_month` 1–6 + `net_sales` | line | integer period column |
| `"2026-10-01"`, `"2026-11-01"` with latest `2026-11-24` | line, partial | month-start dates count as months |
| last month `2026-10`, latest `2026-10-31` | line, not partial | month complete |
| months out of order | bar | not sorted |
| store change `+469`, `-238` | none | negative values |
| region + store with repeats | none | x not unique |
| only numbers, no text column | none | no x |
| `store` + `store_key` only | none | a key isn't a measure |
| a `None` in the measure | none | missing value |
| 30 stores | none | more than 24 bars |

---

## 6. Constants you can tune (`agent/charts.py`)

| Constant | Default | Effect |
|---|---|---|
| `MAX_BARS` | `24` | most bars before the chart is dropped |
| `TIME_NAME` | `date\|day\|week\|month\|quarter\|year\|period` | which integer columns count as periods |
| `ISO_PERIOD` | `^\d{4}-\d{2}(?:-\d{2})?$` | which text values count as dates/months |
| `MEASURE_NAME` | `sales\|revenue\|amount\|value\|margin\|units\|qty\|quantity\|txns\|transactions` | which measure wins when there are several |
| `KEY_NAME` | ends in `key` / `id` | columns never charted as measures |

---

## 7. Limits

- **It charts the last successful query**, like the table. If Claude ends with a small check query,
  the chart follows that one (or there is none, for a single row).
- **It can't know intent.** It sees only the rows: if the user wanted units but the query returned
  `net_sales` first, `net_sales` is charted.
- **One measure only.** A current-vs-prior-year query shows just the first matching measure; the UI
  draws `y[0]` only.
- **No negative values.** Changes, differences and losses get no chart, because bars are drawn from
  zero.
- **Partial marking is monthly only.** Weekly, quarterly or daily series are never marked partial.
- **Masked text can stop a chart:** if a label column is masked (e.g. every value becomes `[NAME]`),
  its values repeat, so it isn't used as x.
- **The fallback date lookup costs one small Snowflake query**, only for line charts when Claude didn't
  call `current_date` itself. If that lookup fails, the line is drawn without the partial mark.
