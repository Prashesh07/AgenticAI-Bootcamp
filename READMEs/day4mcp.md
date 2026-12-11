# Day 4: warehouse tools over MCP

On Day 3 the app drove a fixed loop: Claude wrote SQL, the app ran it, retried up to 3 times on an
error, then sent the rows back. On Day 4 Claude drives the work itself. It gets a set of **warehouse
tools** through an MCP server, decides which to call and how often, reads its own errors, and
answers in plain text.

Last updated: 2026-12-10.

---

## 1. The big picture

```
Day 3 (app drives)                          Day 4 (Claude drives)
──────────────────                          ─────────────────────
question                                    question
  → Claude returns SqlReply {sql}             → Claude, with tools list_tables / describe_table /
  → app checks SELECT/WITH, runs it             sample_rows / run_sql / current_date
  → error? app re-prompts (max 3)             → Claude calls a tool → result → calls another …
  → rows? app sends rows back                   (as many as needed, up to max_turns=15)
  → Claude writes the reply                   → Claude writes the final answer (plain text)
```

The win: Claude can **explore** (check a column, look at sample values, run a sanity check) and
**investigate "why" questions** over several queries, instead of being limited to one query and a
fixed retry loop.

### What is MCP?
MCP (Model Context Protocol) is a standard way to give Claude tools. A *server* lists tools (name,
description, input schema); Claude reads the descriptions to decide what to call; the server runs the
call and returns text. Tool names show up to Claude as `mcp__<server>__<tool>`, e.g.
`mcp__warehouse__run_sql`.

---

## 2. Files changed

| File | What changed |
|---|---|
| `agent/mcp_server.py` | **New.** The `warehouse` MCP server and its five tools. |
| `agent/answer.py` | **Rewritten.** One `query()` call per question with the MCP server attached. |
| `agent/answer_day3.py` | **New.** A copy of the Day 3 `answer.py`, to compare or fall back to. |
| `agent/prompts.py` | Instructions rewritten for tools; generic "don't assume seasonal effects" rule; "why" playbook. |
| `README.md` | Short Day 4 section. |
| `app/steps.py`, `app/contract.py`, UI | **Unchanged**: they already understood tool calls. |
| `pyproject.toml`, `Dockerfile` | **Unchanged**: no new package needed. |

---

## 3. `agent/mcp_server.py`: the warehouse tools

### Which MCP approach, and why
Two options existed:
- **Stdio server** (official `mcp` package, `FastMCP`): a separate process the SDK starts and talks
  to over stdin/stdout.
- **In-process server** (`create_sdk_mcp_server` from `claude_agent_sdk`): the tools are plain async
  Python functions inside the app.

I chose **in-process**: it is already in the installed SDK (0.2.177), needs no extra package or
subprocess, and the tools can call `a
@tool(
    "run_sql",
    "Run ONE read-only Snowflake query (SELECT or WITH … SELECT, no semicolon-separated batches) and "
    f"return its rows as JSON, at most {db.MAX_ROWS}; aggregate in SQL rather than fetching raw rows. "
    "Use full table names, e.g. RETAIL_MEDALLION.POWERBI.FACT_SALES. On failure it returns the "
    "Snowflake error: read it, fix the query and call again.",
    {"sql": str},
)
async def run_sql(args: dict) -> dict:
    sql = args.get("sql", "")
    if problem := check_sql(sql):
        return _text(f"Rejected, nothing was run: {problem}", error=True)
    rows, error = await _query(sql.strip().rstrip(";"))
    if rows is None:
        return _text(error, error=True)
    note = f"\n(Only the first {db.MAX_ROWS} rows are shown; there may be more.)" if len(rows) >= db.MAX_ROWS else ""
    return _text(f"{len(rows)} rows\n{json.dumps(rows, default=str)}{note}")
gent/db.py` directly, so the Snowflake connection logic is not
duplicated.

### The tools

| Tool | Input | What it does |
|---|---|---|
| `list_tables` | none | Tables/views in the configured schema from `INFORMATION_SCHEMA.TABLES`: full name, type, row count (null for views), comment. |
| `describe_table` | `table` | Columns of one table from `INFORMATION_SCHEMA.COLUMNS`: name, type, nullable, comment. |
| `sample_rows` | `table`, `n` (default 5, max 20) | `SELECT * … LIMIT n`, to see how values are spelled. |
| `run_sql` | `sql` | Runs one read-only query; returns `"N rows"` + JSON rows (max 100). |
| `current_date` | none | Today's date **and** the latest loaded sales day (`MAX(SALES_DATE)`). |

Each tool is a function decorated with `@tool(name, description, input_schema)`. The description
matters: it is what Claude reads to decide when to call the tool.

```python
@tool("run_sql", "Run ONE read-only Snowflake query ... On failure it returns the Snowflake error: "
      "read it, fix the query and call again.", {"sql": str})
async def run_sql(args: dict) -> dict:
    ...
WAREHOUSE = create_sdk_mcp_server(name="warehouse", version="1.0.0", tools=TOOLS)
TOOL_NAMES = ["mcp__warehouse__list_tables", ...]   # used as the allow-list in answer.py
```

### How a tool returns
Every tool returns `{"content": [{"type": "text", "text": ...}], "is_error": bool}`.
- Success → the rows as JSON text.
- Failure → `is_error: True` and a message Claude can act on. **No tool ever raises**: `_query()`
  catches `DBError` (and any connection error) and turns it into text.
- A Snowflake error is returned as *first line* + *full message*, e.g.
  `000904 (42000): SQL compilation error: ... invalid identifier 'NET_SALES_AMOUNT'`.

The DB call is synchronous, so it runs in `asyncio.to_thread(db.run, sql)` to keep the event loop
free (the UI keeps streaming meanwhile).

### Read-only safety (defence in depth)
1. **The Snowflake role** (`AGENT_READONLY`): the real guarantee; it has no write grants.
2. **`check_sql()` inside `run_sql`**, before anything reaches Snowflake:
   - empty → rejected
   - any `;` other than one trailing → rejected (no batches like `SELECT 1; DROP TABLE x`)
   - must start with `SELECT` or `WITH` → rejects DROP, DELETE, INSERT, CREATE, GRANT, and a write
     hidden behind a leading `-- comment`
   - `SYSTEM$` functions → rejected (they can act on the account even inside a SELECT)
3. **Table names** for `describe_table` / `sample_rows` must match `^[A-Za-z_][A-Za-z0-9_$]*$`,
   so they can't inject SQL.
4. **The prompt** tells Claude never to write data-changing SQL (it refuses before calling a tool).
5. **The agent options** give Claude no Bash/Read/Write, so it has no other way to touch anything.

Known limit: a `;` inside a string literal (`WHERE name = 'a;b'`) is rejected too. Acceptable here.

---

## 4. `agent/answer.py`: the agent loop

The whole manual loop (`SqlReply`, `MAX_QUERIES`, `_rows_prompt`, the second "now answer" call) is
gone. One `query()` call now does everything:

```python
options = ClaudeAgentOptions(
    system_prompt=SYSTEM_PROMPT,
    mcp_servers={"warehouse": WAREHOUSE},   # attach the in-process server
    tools=[],                               # no built-in tools at all (no Bash/Read/Write)
    allowed_tools=TOOL_NAMES,               # the 5 warehouse tools run without asking
    permission_mode="dontAsk",              # anything else is denied, never prompted
    setting_sources=[],                     # ignore settings files
    max_turns=15,                           # a "why" takes ~6–10 calls; room for errors
    max_budget_usd=1.00,                    # raised from 0.50 (see section 8)
    resume=SESSIONS.get(chat_id),           # follow-ups keep the chat's context
)
```

Note `tools` vs `allowed_tools`: `tools=[]` removes the built-in tools; `allowed_tools` says which
tools may run *without a permission prompt*. MCP tools are listed by exact name (not a wildcard) to
be explicit.

There is **no `output_format`** any more: the final answer is plain text, taken from
`ResultMessage.result` into `turn.text`.

### Streaming to the UI
`answer()` yields `turn` after **every** SDK message, so the UI shows each tool call as it starts
and finishes, not only the final answer.

### Stopping early
If the run ends with an error subtype, the user gets a clear note appended to whatever text exists:
- `error_max_turns` → "I stopped after 15 steps without finishing."
- `error_max_budget_usd` → "I stopped because this question reached the $1.00 cost limit."

---

## 5. How tool calls map to the UI

The UI contract (`app/contract.py`) did not change. The mapping:

| UI field | Filled from |
|---|---|
| `turn.steps` | `record_steps()` in `app/steps.py` (unchanged): each `ToolUseBlock` becomes a `Step` (prefix `mcp__warehouse__` stripped, short input, `full_input`, `by="claude"`); the matching `ToolResultBlock` finishes it (first line as result, full output, ok/failed). |
| `turn.sql` | `_record_query()` in `answer.py`: the SQL of the **last successful** `run_sql`. |
| `turn.rows` | Same helper: parses line 2 of the `run_sql` result (`"N rows"` then JSON). |
| `turn.text` | `ResultMessage.result`. |
| `turn.usage` | `_add_usage()`: tokens + cost added up from each `ResultMessage`. |

Why parse rows from the tool result and not from `Step.full_output`? `full_output` is cut at 4,000
characters for the UI, which would break the JSON for larger results.

---

## 6. `agent/prompts.py`: what Claude is told

The docs (`schema.md`, `rules.md`, `metrics.md`) are still injected as before. The instructions now:

- **List the tools** and what each is for.
- **Rules**: stay on topic; follow `<query_rules>`/`<metrics>`; check names with `describe_table` /
  `sample_rows` instead of guessing; Snowflake SQL (`DATE_TRUNC`, `DATEADD`, full table names);
  read-only only; aggregate in SQL (100-row cap); on an error, read it and fix the query; if the data
  can't answer, say so; no personal data; **don't assume seasonal, festival or promotional
  effects**: check the data for them and label hypotheses as such; stop exploring once answered.
- **"Why" playbook** (`<why_playbook>`):
  1. Confirm the metric and the two periods (and the same period last year, to see in the data
     whether the change repeats every year).
  2. Quantify: both values, absolute and % change.
  3. Decompose by region, district, store, category, subclass, brand; rank contributors.
     (No channel dimension and no returns in this warehouse.)
  4. Drill into top contributors: volume vs price/mix, discounts, store openings/closures,
     missing days.
  5. Report with numbers, rank drivers, separate data from hypotheses, say what data would confirm.
- **Format**: lead with the answer; Rs with thousands separators; % to one decimal; always state the
  period.

### "Today" vs `CURRENT_DATE`
`docs/rules.md` rule 8 says relative periods count from the **latest loaded sale**, not the calendar.
So `current_date` returns both:
`{"today": "2026-12-10", "latest_sales_date": "2026-11-24"}` → "last month" = **October 2026**.

---

## 7. Test results (run live against Snowflake)

| Question | Tool calls | Outcome | Cost |
|---|---|---|---|
| Which tables are in the warehouse? | `list_tables` | 5 views listed, no SQL | $0.040 |
| What were net sales last month? | `current_date`, `run_sql` | **Rs 3,900.20** (Oct 2026), verified by a direct query | $0.011 |
| Top 5 departments by net sales this year | `current_date`, `run_sql` | Grocery 11,866 · Dairy 10,610 · Bakery 10,157 · Beverages 8,656 · Household 1,613; noted "department" = `CATEGORY` | $0.013 |
| Net sales by region for last month | `current_date`, `run_sql` | All in Central (Rs 3,900.20, Oct 2026); no seasonal claims | $0.041 |
| Wrong column (`NET_SALES_AMOUNT`) | `run_sql` (failed) | Showed the Snowflake error; with a looser ask, used `NET_SALES` instead | $0.008–0.012 |
| Why did net sales change Nov vs Oct 2026? | 4 calls | Compared like-for-like 1–24 of each month (+24.8%), split by KPI, category, region, stores; compared with last year (+10.2%); listed limits | $0.040 |
| Follow-up: which store contributed most? | 1 call | Session resumed; Central Plaza +Rs 469, Lakeside −Rs 238 | $0.068 |
| `drop table …` / `DELETE …` | none | Claude refused; the tool also rejects them when called directly | $0.004–0.032 |

Note: the dataset is small (~Rs 3,600–4,400 per month, 5 stores, one region), so the numbers look
small but are correct.

---

## 8. Open risks and things to watch

- **Cost:** most questions cost $0.01–0.07. The budget cap was raised to $1.00 so a long
  investigation isn't cut off; nothing in testing came close.
- **`max_turns` hit:** the user gets partial text plus a "stopped after 15 steps" note.
- **Large results:** `run_sql` caps at 100 rows and says so; the prompt asks Claude to aggregate.
- **`turn.sql` shows the *last* query**, which may be a sanity check rather than the main query.
- **Not verified live:** Claude fixing a failed query and retrying on its own (in tests it either
  knew the column from the schema or was told to run the query "exactly"); the browser view itself;
  `just check 4` (its SQL targets the old Postgres `gold.*` tables).
- **Confirm the role:** the text guard is a backstop; make sure `SNOWFLAKE_ROLE=AGENT_READONLY`.

---

## 9. How to fall back to Day 3

In `app/server.py`, change

```python
from agent.answer import answer
```

to

```python
from agent.answer_day3 import answer
```

The app reloads by itself (`just start` runs uvicorn with `--reload`).
