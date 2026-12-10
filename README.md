# Retail agent: bootcamp starter

The app you build over the ten days of the Ycotek bootcamp's AI module: a chat that answers
questions about the retail warehouse in plain English.

You need Docker, [just](https://just.systems/man/en/packages.html) and an Anthropic API key.

```bash
cp .env.example .env     # add your Anthropic API key
just start               # builds the app, loads the warehouse once, serves the chat
```

Then open http://localhost:8501. The first start builds the image and loads the seeded warehouse,
which takes a few minutes; later starts take seconds.

The app runs in Docker with this folder mounted, so your edits reload by themselves. Claude works
inside the container too, so the commands it runs can't reach the rest of your laptop.

```bash
just check 1             # the day's check, with just start running; `all` runs days 3 to 9
just stop                # stop everything; the warehouse keeps its data
just install             # optional: a local environment, so your editor knows the packages
```

## What is already here

- `app/` is the chat UI. Don't edit it. It calls `answer()` and draws whatever fields of the
  returned `Answer` (`app/contract.py`) are filled.
- `agent/answer.py` is where you start. It yields one `Answer` and does nothing else yet.
- `docs/` describes the warehouse for the agent: tables, metric definitions and query rules.
- `db/seed.py` builds a seeded copy of the Gold layer, for days 1–2 and as a fallback later.
- `checks/` holds each day's check questions and the checker behind `just check`.
- `playground/` is a small file with bugs, for day 1. `git checkout playground/` puts it back.

## Day 4: warehouse tools over MCP

Claude no longer hands SQL back to the app. `agent/mcp_server.py` defines an MCP server named
`warehouse` with five tools: `list_tables`, `describe_table`, `sample_rows`, `run_sql` and
`current_date`. Claude calls them as often as a question needs, reads errors and retries, and
answers in plain text.

- **How it starts:** in-process. `create_sdk_mcp_server` from `claude-agent-sdk` runs the
  tools inside the app process and calls `agent/db.py` directly. There's no subprocess to start
  and no extra package, and the app passes it to the agent in `agent/answer.py`
  (`mcp_servers={"warehouse": WAREHOUSE}`).
- **Read-only, twice over:** `run_sql` only runs a single `SELECT` / `WITH` statement. It rejects
  semicolon batches and `SYSTEM$` functions. The connection should also use a read-only role
  (`SNOWFLAKE_ROLE`, e.g. `AGENT_READONLY`).
- **Limits per question:** Claude only gets the warehouse tools (no Bash, Read or Write). Each
  question is capped at `max_turns=15` and `max_budget_usd=1.00`.
- **Day 3 fallback:** the Day 3 flow is kept in `agent/answer_day3.py`. To switch back, import
  `answer` from it in `app/server.py`.

## Your own Gold layer

From day 3 the agent queries the Gold layer you built in Module 2. Set `APP_DATABASE_URL` in `.env`
to a read-only role on it, using `host.docker.internal` for a database on your machine, then
restart. For day 6, `WAREHOUSE_ADMIN_URL=… just customers` adds loyalty customers to it.

Each day's finished result lives on the `day-NN` branch, published after that day's check.
