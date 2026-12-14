# How one question travels through the agent

This note follows one analytics question from the browser to Snowflake and back, and explains every
function on the way. The running example is a real run of:

> **"Why did the net sales YoY% drop in 2025 Q4?"**

Last updated: 2026-12-14 (Day 4 MCP tools, Day 5 guardrails and masking, charts).

Related: [day5guardsandmasks.md](day5guardsandmasks.md) (guardrails in depth), [chart.md](chart.md)
(how charts are picked).

---

## 1. The whole cycle at a glance

```
 Browser (app/static/index.html)
   │  liveAnswers(): POST /api/ask {question, chat_id, user}
   ▼
 FastAPI (app/server.py)
   │  ask() → events() → async for snapshot in answer(...)
   ▼
 Agent (agent/answer.py)
   │  answer(): 1. QUESTION GUARD check_question() → refused? set turn.blocked, STOP
   │            2. build ClaudeAgentOptions, call claude_agent_sdk.query()
   ▼
 Claude Agent SDK  ── runs the Claude Code engine, which talks to the Anthropic API (the model)
   │
   │  ┌──────────────── agent loop, repeated up to max_turns = 15 ────────────────┐
   │  │ 1. Claude thinks, then asks for a tool  → AssistantMessage [ToolUseBlock]  │
   │  │ 2. SDK calls the in-process MCP server  → agent/mcp_server.py tool         │
   │  │       run_sql → check_sql → _query → db.run → Snowflake → mask_rows        │
   │  │ 3. Tool result goes back to Claude      → UserMessage [ToolResultBlock]    │
   │  └─────────────────────────────────────────────────────────────────────────────┘
   │  4. Claude writes the answer                → AssistantMessage [TextBlock]
   │  5. Run summary (text, cost, session id)    → ResultMessage
   ▼
 For EVERY message: record_steps() → _record_query()
                    (ResultMessage: _add_usage, SESSIONS, _chart → pick_chart)
   │  yield turn   (an Answer object)
   ▼
 FastAPI: snapshot.model_dump_json() → "data: {...}\n\n"   (server-sent events)
   ▼
 Browser: draw() redraws the steps, SQL, rows, chart, text and cost after every snapshot
```

Key idea: **the app no longer decides which SQL to run**. It hands Claude the tools and streams back
whatever Claude does with them.

---

## 2. Step by step, with the functions involved

### Step 1: the browser sends the question
**File:** `app/static/index.html`

| Function | What it does |
|---|---|
| `liveAnswers(question, signal)` | `POST /api/ask` with JSON `{question, chat_id, user}`, then reads the streamed response chunk by chunk, splits it on blank lines (`\n\n`), and yields each `data: {...}` event as a parsed `Answer`. Stops at `event: done`. |
| `chatId` | One id per chat, kept in `sessionStorage`. The same id on a follow-up question makes the agent resume the same Claude session. |
| `user` | A random id kept in `localStorage`; identifies the browser. |
| `draw(node, ans, live, elapsed)` | Redraws one answer from the latest snapshot: step trail, rows table, text, and a meta line with step count, seconds, cost and "Show SQL". |
| `summary(ans, live, done)` | The one-line header: "Working · run sql…" while running, a summary when done. |

### Step 2: the server streams the answer
**File:** `app/server.py`

| Function | What it does |
|---|---|
| `ask(body: Question)` | The `/api/ask` endpoint. Returns a `StreamingResponse` with `media_type="text/event-stream"`. |
| `events()` (inside `ask`) | `async for snapshot in answer(question, chat_id, user)`, then sends each one as `data: <snapshot.model_dump_json()>`. Ends with `event: done`. |

The server never waits for the whole answer: each `yield` from the agent goes out to the browser
immediately, which is why steps appear one by one.

### Step 3a: the question guard (Day 5)
**Files:** `agent/answer.py`, `agent/guardrails.py`

Before any agent run, `answer()`:
1. adds a `Step(tool="check question", by="app")` and yields it, so the UI shows the check at once;
2. calls `check_question(question)`:
   - `INJECTION_HINTS` / `BULK_PII_HINTS` regex → refuse at $0;
   - otherwise `classify()` asks Haiku (`claude-haiku-5-5`, `tools=[]`, JSON-schema output) for a
     label; only `store_question` passes; anything missing or unknown refuses (fails closed);
3. `log_decision("question", question, refused)` → one masked line in `.decisions.jsonl`;
4. `turn.usage = Usage(cost_usd=cost)`: the check's cost starts the run's total;
5. if refused: `turn.blocked = reason`, a polite `turn.text`, yield, **return**. `query()` is never
   called and no session is saved.

For the example question, the check returns `store_question` → allowed (~$0.0003).

### Step 3b: the agent starts a Claude run
**File:** `agent/answer.py`

`answer()` builds the options:

| Option | Value | Why |
|---|---|---|
| `system_prompt` | `SYSTEM_PROMPT` (`agent/prompts.py`) | The warehouse docs plus rules and the "why" playbook (step 4). |
| `mcp_servers` | `{"warehouse": WAREHOUSE}` | Attaches the in-process tool server (step 6). |
| `tools` | `[]` | No built-in tools: no Bash, Read, Write or web access. |
| `allowed_tools` | `TOOL_NAMES` | The 5 warehouse tools run without asking for permission. |
| `permission_mode` | `"dontAsk"` | Anything not allowed is denied silently, never prompted. |
| `setting_sources` | `[]` | Ignore any settings files on disk. |
| `max_turns` | `15` | Hard stop on the number of agent turns. |
| `max_budget_usd` | `1.00` | Hard stop on cost per question. |
| `resume` | `SESSIONS.get(chat_id)` | Continue this chat's earlier conversation, if any. |

Then `query(prompt=question, options=options)` starts the run and returns an **async stream of
messages**. The agent loops over that stream (step 7).

### Step 4: what Claude knows before it starts
**File:** `agent/prompts.py` → `SYSTEM_PROMPT = WAREHOUSE_DOCS + INSTRUCTIONS`

| Part | Source | Matters for this question because… |
|---|---|---|
| `<schema>` | `docs/schema.md` | Claude knows `FACT_SALES`, `DIM_DATE`, `NET_SALES` without calling a tool. |
| `<query_rules>` | `docs/rules.md` | Rule 8: "today" = latest loaded sale. Rule 10: **no rows means no data, not zero**: say the data doesn't cover the period. |
| `<metrics>` | `docs/metrics.md` | **PY** = same `ISO_WEEK` and `ISO_DAY_OF_WEEK` one `ISO_YEAR` earlier; **YoY %** = (this year − PY) ÷ PY. |
| `<rules>` | `INSTRUCTIONS` | Explore before answering; check names when unsure; Snowflake SQL; read-only; fix errors; don't assume seasonal effects; stop when answered. |
| `<why_playbook>` | `INSTRUCTIONS` | Confirm periods → quantify → decompose by dimension → drill into top contributors → report drivers and separate facts from hypotheses. |
| `<format>` | `INSTRUCTIONS` | Rs with separators, % to one decimal, always state the period. |

### Step 5: the agent loop (inside the SDK)
The SDK runs the Claude Code engine, which calls the Anthropic API. Each **turn** is one model
call. On each turn Claude either asks for one or more tools, or writes the final text.

The messages the stream produces, in order (from the real run in section 3):

| SDK message | Content | Meaning |
|---|---|---|
| `SystemMessage` (`init`) | session id, tools, MCP servers | The run has started. |
| `AssistantMessage` | `ThinkingBlock` | Claude reasoning (not shown as a step). |
| `AssistantMessage` | `ToolUseBlock` (`mcp__warehouse__run_sql`, `{"sql": …}`) | Claude asks for a tool. |
| `UserMessage` | `ToolResultBlock` (`tool_use_id`, text, `is_error`) | The tool's answer, fed back to Claude. |
| `AssistantMessage` | `TextBlock` | The final answer. |
| `ResultMessage` | `result`, `session_id`, `usage`, `total_cost_usd`, `num_turns`, `subtype` | The run is over. |

(`SystemMessage(thinking_tokens)` and `RateLimitEvent` also appear; they are bookkeeping.)

### Step 6: a tool call is executed
**File:** `agent/mcp_server.py`. The server runs **inside the app process**
(`create_sdk_mcp_server`); the SDK routes each `mcp__warehouse__*` call to the matching Python function.

| Tool (what Claude calls) | Function | What happens |
|---|---|---|
| `current_date` | `current_date(args)` | `SELECT MAX(sales_date) FROM FACT_SALES`; returns `{"today", "latest_sales_date"}`. |
| `list_tables` | `list_tables(args)` | Reads `INFORMATION_SCHEMA.TABLES` for the schema. |
| `describe_table` | `describe_table(args)` | Checks the name with `_table()`, reads `INFORMATION_SCHEMA.COLUMNS`. |
| `sample_rows` | `sample_rows(args)` | `SELECT * … LIMIT n` (n ≤ 20); a quick look, not every value. Rows masked with `mask_rows`. |
| `run_sql` | `run_sql(args)` | The workhorse; see below. |

`run_sql` in detail:

```
run_sql({"sql": ...})
 ├─ check_sql(sql)            agent/guardrails.py: strip literals and comments, then reject empty,
 │                            unbalanced quotes, ';' batches, not SELECT/WITH, FOR UPDATE,
 │                            SELECT … INTO, pg_sleep / SYSTEM$, write and DDL words
 ├─ log_decision("sql", sql, refused)            every query, allowed or refused
 │     └─ rejected → _text("Rejected, nothing was run: …", error=True)   (Snowflake never called)
 ├─ _query(sql)
 │     └─ asyncio.to_thread(db.run, sql)        run in a thread so streaming continues
 │           └─ db.run(sql)                     agent/db.py
 │                 ├─ db.connect()              new Snowflake connection from SNOWFLAKE_* env vars,
 │                 │                            60 s statement timeout, role e.g. AGENT_READONLY
 │                 ├─ cursor.execute(sql)
 │                 ├─ cursor.fetchmany(MAX_ROWS=100)
 │                 └─ plain(value)              Decimal → float, date → ISO text; columns lowercased
 │     └─ DBError → "<first line>\n\nFull error:\n<message>"   (masked, never raised)
 ├─ mask_rows(rows)           PII columns → [NAME]/[EMAIL]/[PHONE]; emails and phones in any text
 └─ _text("N rows\n[...masked json...]" + note if 100 rows were hit
          + "(N personal values were hidden.)" if any were masked)
```

Helpers used by every tool:

| Helper | Role |
|---|---|
| `_text(value, error)` | Wraps the result as `{"content": [{"type": "text", …}], "is_error": …}`. |
| `_query(sql)` | Runs `db.run` off the event loop and turns any error into text. |
| `_table(name)` / `IDENTIFIER` | Accepts only bare names like `FACT_SALES`, so names can't inject SQL. |
| `_schema()` | Reads `SNOWFLAKE_DATABASE` / `SNOWFLAKE_SCHEMA`. |

A tool **never raises**: an error goes back to Claude as an `is_error` result, so Claude can read it
and send a corrected query on the next turn.

### Step 7: each message updates the Answer
**Files:** `agent/answer.py`, `app/steps.py`

For every message from the stream, `answer()` runs:

| Function | File | What it does |
|---|---|---|
| `record_steps(turn, message)` | `app/steps.py` | Appends the raw message to `turn.messages` (via `_raw`, for the message panel). On a `ToolUseBlock` → `_start()` makes a `Step` (prefix `mcp__warehouse__` stripped, short input such as the SQL, `full_input`). On a `ToolResultBlock` → finds the step by `tool_use_id` and `_finish()` fills result, full output, ok/failed. |
| `_record_query(turn, message)` | `agent/answer.py` | On a successful `run_sql` result, sets `turn.sql` to its SQL and `turn.rows` to its parsed rows. The **last** successful query wins. |
| `_add_usage(turn, message)` | `agent/answer.py` | On the `ResultMessage`: adds input tokens (including cache reads and writes), output tokens and `total_cost_usd` to `turn.usage`. |
| `SESSIONS[chat_id] = message.session_id` | `agent/answer.py` | Remembers the session so the next question in this chat resumes it. |
| `_chart(turn)` → `pick_chart(rows, latest_sales_date)` | `agent/answer.py`, `agent/charts.py` | On the `ResultMessage`: picks a line, bar or no chart from `turn.rows`. For a line chart without a known latest sales day, calls the `current_date` tool once to mark a partial last month. See [chart.md](chart.md). |
| final text | `agent/answer.py` | `turn.text = message.result`; if the run stopped on `error_max_turns` or `error_max_budget_usd`, a "stopped" note is added. |

Then `yield turn`, which goes to step 2 and on to the browser.

### Step 8: what the UI receives
**File:** `app/contract.py`. Each snapshot is an `Answer`:

| Field | Filled from | Shown as |
|---|---|---|
| `steps: list[Step]` | `answer()` (the `check question` step) and `record_steps` | The step trail: `check question → allowed`, `run_sql(SELECT …) → 6 rows` with ✓/✗ |
| `sql` | `_record_query` | "Show SQL" |
| `rows` | `_record_query` (already masked) | The table under the answer |
| `chart` | `_chart` → `pick_chart` | A line or bar chart above the table, "last month not complete yet" when partial |
| `blocked` | question guard | "Not answered: Refused because <reason>." |
| `text` | `ResultMessage.result` | The answer itself; the UI treats the answer as done once it's set |
| `usage` | question check cost + `_add_usage` | `$0.036` in the meta line |
| `messages` | `record_steps` → `_raw` | The raw SDK message log panel |

`Step` fields: `tool`, `input` (one line), `full_input`, `result` (short), `full_output` (cut at 4,000
characters), `ok`, `by` (`"claude"` for tool calls, `"app"` for the question check).

---

## 3. Worked example: "Why did the net sales YoY% drop in 2025 Q4?"

*(This run was on 2026-12-11, before Day 5. Today the same question would first show a
`check question → allowed` step (~$0.0003), and each `run_sql` would be logged and its rows masked;
there is no PII in these views, so nothing would be hidden. The answer's last query returned one row,
so no chart would be drawn.)*

A real run on 2026-12-11: **3 tool calls, 4 turns, 23 s, $0.036.**

| # | Claude's call | Why | Result |
|---|---|---|---|
| 1 | `current_date()` | Rule 8: find what data is loaded | `{"today": "2026-12-11", "latest_sales_date": "2026-11-24"}` |
| 2 | `run_sql(WITH d AS (… DIM_DATE c JOIN DIM_DATE p ON p.ISO_YEAR = c.ISO_YEAR-1 AND p.ISO_WEEK = c.ISO_WEEK AND p.ISO_DAY_OF_WEEK = c.ISO_DAY_OF_WEEK …) …)` | Playbook steps 1–2: current vs PY by month for Q3–Q4 2025, using the `<metrics>` PY definition, with transactions, units, discount and stores | 6 rows; the PY columns are almost all empty |
| 3 | `run_sql(SELECT MIN(SALES_DATE), MAX(SALES_DATE) FROM FACT_SALES)` | Playbook step 4 "data gaps": why is PY empty? | Sales start **2025-01-01** |

**Answer (summarised):** Q4 2025 YoY% can't be measured, because there is no 2024 data; only 29 Dec
2025 has a PY match (1 Jan 2025), which gives a meaningless +3,318%. Claude gave Q4 2025 monthly net
sales (Oct Rs 3,825, Nov Rs 3,985, Dec Rs 4,063) and Q3 for context as **not YoY**, called the
"dashboard compares against a partial PY" idea a hypothesis, and offered the 2026 vs 2025 YoY.

What this shows about the cycle:
- Claude checked the **premise** of the question ("YoY dropped") before decomposing anything.
- `rules.md` rule 10 and the `<metrics>` PY definition drove the result, not hand-written app logic.
- It stopped after 3 calls: the playbook's later steps (decompose, drill down) were pointless
  without a PY.

### When the data *does* cover both periods
For a question like "why did net sales change in Nov 2026 vs Oct 2026?" the same cycle ran 4 queries:
1. `current_date` → November is loaded only to the 24th, so compare 1–24 of each month.
2. `run_sql`: totals plus KPIs (transactions, units, average basket, discount %) for both periods.
3. `run_sql`: the change by category, ranked.
4. `run_sql`: the change by region, plus the same months last year.
Then a ranked list of drivers, with facts kept apart from hypotheses.
A YoY question on 2026 would follow the same pattern with PY joins instead of month-on-month.

---

## 4. Failure paths

| What goes wrong | Where it's caught | What Claude / the user sees |
|---|---|---|
| Bad column or SQL error | `_query` catches `DBError` | `is_error` result with the Snowflake message; Claude fixes the query on the next turn; the step shows ✗. |
| Injection, off-topic or personal-data question | `check_question` before the agent | "Not answered: Refused because …"; the agent never runs; logged. |
| Classifier can't be reached or returns no label | `classify()` catches it | Refused ("the safety check couldn't classify the question"): fails closed. |
| Write attempt (`DROP`, `DELETE`, `a; b`) | `check_sql` in `run_sql` | "Rejected, nothing was run: …"; Snowflake is never called; logged. Usually Claude refuses before even calling. |
| Personal data in a result | `mask_rows` in `run_sql` / `sample_rows` | Values replaced by `[NAME]`, `[EMAIL]`, `[PHONE]`; "N personal values were hidden". |
| Bad table name in `describe_table` / `sample_rows` | `_table()` / `IDENTIFIER` | "Pass a bare table name …" |
| Query over 60 s | `STATEMENT_TIMEOUT_IN_SECONDS` in `db.connect` | A Snowflake timeout error, returned like any other `DBError`. |
| More than 100 rows | `db.MAX_ROWS` in `db.run` | The first 100 rows plus "there may be more"; Claude should aggregate instead. |
| Snowflake unreachable or env var missing | `_query`'s catch-all `except` | `ExceptionName: message` as an `is_error` result. |
| 15 turns used | SDK, `max_turns` | `ResultMessage.subtype = "error_max_turns"` → "I stopped after 15 steps without finishing." |
| $1.00 spent | SDK, `max_budget_usd` | `"error_max_budget_usd"` → "I stopped because this question reached the $1.00 cost limit." |
| Any non-warehouse tool | `tools=[]` + `dontAsk` | Not available to Claude at all. |

---

## 5. Things worth knowing

- **One Snowflake connection per tool call.** `db.run` opens and closes a connection each time;
  simple, but adds connection time to every query.
- **The prompt is re-sent every turn.** Docs plus the conversation so far go to the model on each
  turn (mostly from the prompt cache), so cost grows with the number of tool calls and the size of
  results: keep results aggregated.
- **Follow-ups resume the session**, so a follow-up's cost includes re-reading the earlier context.
- **`turn.sql` / `turn.rows` show the last successful query**, which may be a small check query
  (like call 3 above) rather than the main analysis. Every query is still in the step trail. The
  chart follows the same rows, so it charts that last query too (or nothing, if it had one row).
- **Every question pays for the guard:** ~2–3 s and ~$0.0003 for the classifier before the agent
  starts; regex refusals are instant and free.
- **UI header wording:** `summary()` in `index.html` counts steps named `run_query` (an older tool
  name), so for `run_sql` it falls back to "N steps". Cosmetic only.
- **Debugging a run:** open the message log panel in the UI (it shows `turn.messages`), or post to
  `/api/ask` from a script and print `steps`, `sql`, `usage` and `text`.
