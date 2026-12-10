"""The "warehouse" MCP server: the tools Claude uses to explore and query Snowflake.

It runs in-process (the SDK's create_sdk_mcp_server), so the tools call agent/db.py directly;
there is no subprocess to start. Every tool returns text, and a failure comes back as an
is_error result Claude can read and fix, never as a raised exception.
"""

import asyncio
import json
import os
import re
from datetime import date

from claude_agent_sdk import create_sdk_mcp_server, tool
from snowflake.connector.errors import Error as DBError

from agent import db

SERVER_NAME = "warehouse"

# The only statements run_sql accepts: one SELECT, or WITH … SELECT. The AGENT_READONLY role is the
# real guarantee; this check stops a write before it reaches Snowflake at all.
READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
# SYSTEM$ functions can act on the account (e.g. cancel queries) even inside a SELECT.
SYSTEM_FUNCTION = re.compile(r"\bsystem\$", re.IGNORECASE)
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
MAX_SAMPLE = 20


def _schema() -> tuple[str, str]:
    return os.environ["SNOWFLAKE_DATABASE"].upper(), os.environ["SNOWFLAKE_SCHEMA"].upper()


def _text(value: object, error: bool = False) -> dict:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return {"content": [{"type": "text", "text": text}], "is_error": error}


def check_sql(sql: str) -> str | None:
    """Return why the query may not run, or None if it is one read-only statement."""
    body = sql.strip().rstrip(";").strip()
    if not body:
        return "Empty query."
    if ";" in body:
        return "Only one statement is allowed: remove the semicolons and send a single SELECT."
    if not READ_ONLY.match(body):
        return "Only read-only queries are allowed: the query must start with SELECT or WITH."
    if SYSTEM_FUNCTION.search(body):
        return "SYSTEM$ functions are not allowed."
    return None


async def _query(sql: str) -> tuple[list[dict] | None, str]:
    """Run SQL off the event loop; return (rows, "") or (None, an error Claude can act on)."""
    try:
        return await asyncio.to_thread(db.run, sql), ""
    except DBError as e:
        message = str(e).strip()
        return None, f"{message.splitlines()[0] if message else 'Query failed'}\n\nFull error:\n{message}"
    except Exception as e:  # Connection or config problems: report them instead of crashing the agent.
        return None, f"{type(e).__name__}: {e}"


def _table(name: str) -> str | None:
    """The table's full name, or None if the name isn't a plain identifier."""
    if not IDENTIFIER.match(name or ""):
        return None
    database, schema = _schema()
    return f"{database}.{schema}.{name.upper()}"


@tool(
    "list_tables",
    "List the tables and views Claude can query in the warehouse schema, with their full names, "
    "kind (table or view), row count where Snowflake has it cheaply (null for views) and comment. "
    "Call this first when unsure which tables exist.",
    {},
)
async def list_tables(args: dict) -> dict:
    database, schema = _schema()
    rows, error = await _query(
        f"SELECT table_name, table_type, row_count, comment FROM {database}.INFORMATION_SCHEMA.TABLES "
        f"WHERE table_schema = '{schema}' ORDER BY table_name"
    )
    if rows is None:
        return _text(error, error=True)
    for row in rows:
        row["full_name"] = f"{database}.{schema}.{row.pop('table_name')}"
    return _text(rows)


@tool(
    "describe_table",
    "Show one table's columns in order: name, data type, nullable and comment. Pass the bare table "
    "name, e.g. FACT_SALES. Use it to check exact column names before writing SQL.",
    {"table": str},
)
async def describe_table(args: dict) -> dict:
    if not _table(args.get("table", "")):
        return _text("Pass a bare table name such as FACT_SALES (letters, digits and _ only).", error=True)
    database, schema = _schema()
    rows, error = await _query(
        f"SELECT column_name, data_type, is_nullable, comment FROM {database}.INFORMATION_SCHEMA.COLUMNS "
        f"WHERE table_schema = '{schema}' AND table_name = '{args['table'].upper()}' ORDER BY ordinal_position"
    )
    if rows is None:
        return _text(error, error=True)
    if not rows:
        return _text(f"No table named {args['table'].upper()} in {database}.{schema}; call list_tables.", error=True)
    return _text(rows)


@tool(
    "sample_rows",
    f"Return a few rows (n, default 5, at most {MAX_SAMPLE}) from one table, to see what its values "
    "look like (e.g. how regions or categories are spelled). Pass the bare table name.",
    {
        "type": "object",
        "properties": {"table": {"type": "string"}, "n": {"type": "integer", "minimum": 1, "default": 5}},
        "required": ["table"],
    },
)
async def sample_rows(args: dict) -> dict:
    table = _table(args.get("table", ""))
    if not table:
        return _text("Pass a bare table name such as DIM_STORE (letters, digits and _ only).", error=True)
    n = max(1, min(int(args.get("n") or 5), MAX_SAMPLE))
    rows, error = await _query(f"SELECT * FROM {table} LIMIT {n}")
    return _text(error, error=True) if rows is None else _text(rows)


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


@tool(
    "current_date",
    "Return today's calendar date and the latest day with sales loaded in FACT_SALES. Relative "
    "periods ('last month', 'this year') are counted from the latest loaded day (see query rules).",
    {},
)
async def current_date(args: dict) -> dict:
    database, schema = _schema()
    rows, error = await _query(f"SELECT MAX(sales_date) AS latest_sales_date FROM {database}.{schema}.FACT_SALES")
    if rows is None:
        return _text(error, error=True)
    return _text({"today": date.today().isoformat(), "latest_sales_date": rows[0]["latest_sales_date"]})


TOOLS = [list_tables, describe_table, sample_rows, run_sql, current_date]
WAREHOUSE = create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0", tools=TOOLS)
# The names Claude sees, e.g. mcp__warehouse__run_sql; the only tools the agent may call.
TOOL_NAMES = [f"mcp__{SERVER_NAME}__{t.name}" for t in TOOLS]
