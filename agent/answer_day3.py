"""Answer one question from the chat: Claude writes SQL, the app runs it, Claude answers from the rows."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
from snowflake.connector.errors import Error as DBError

from agent import db
from agent.prompts import SYSTEM_PROMPT
from agent.reply import SqlReply
from app.contract import Answer, Step, Usage
from app.steps import record_steps

ROOT = Path(__file__).resolve().parent.parent

# Each chat continues its own Claude session, so follow-up questions keep their context.
SESSIONS: dict[str, str] = {}

# How many queries the app runs for one question, failed ones included, before giving up.
MAX_QUERIES = 3

# The app only runs queries that start with SELECT or WITH (the prompt asks for the same).
READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


async def answer(question: str, chat_id: str, user: str) -> AsyncIterator[Answer]:
    """Yield the answer as it grows; the UI redraws on every yield."""
    turn = Answer()
    prompt = question
    error = ""

    for _ in range(MAX_QUERIES):
        out = SqlReply()
        async for out in _ask_claude(prompt, chat_id, turn):
            yield turn
        if not out.sql:
            # A plain reply: the final answer from the rows, a refusal or a clarifying question.
            turn.text = out.reply or ""
            yield turn
            return

        sql = out.sql.strip()
        turn.sql = sql
        step = Step(tool="run SQL", input=_one_line(sql), full_input={"sql": sql}, by="app")
        turn.steps.append(step)
        yield turn

        rows, error = await _run(sql)
        if rows is None:
            step.done(error.splitlines()[0][:100], error, ok=False)
            yield turn
            prompt = (
                f"The query failed in Snowflake with this error:\n<error>\n{error}\n</error>\n"
                "Fix the query and return the corrected SQL in `sql` and its `explanation`."
            )
            continue

        step.done(f"{len(rows)} rows", rows)
        turn.rows = rows
        yield turn
        prompt = _rows_prompt(rows)

    # Out of queries. If the last one failed, stop; if it ran, Claude still answers from its rows.
    if error:
        turn.text = f"I couldn't get a working query after {MAX_QUERIES} tries. The last error was: {error.splitlines()[0]}"
        yield turn
        return
    out = SqlReply()
    async for out in _ask_claude(prompt + "\nDon't write another query.", chat_id, turn):
        yield turn
    turn.text = out.reply or out.explanation or ""
    yield turn


async def _ask_claude(prompt: str, chat_id: str, turn: Answer) -> AsyncIterator[SqlReply]:
    """Send one prompt in the chat's session; yield the reply so far after each message."""
    out = SqlReply()
    options = ClaudeAgentOptions(
        cwd=str(ROOT),
        system_prompt=SYSTEM_PROMPT,
        tools=[],  # No tools: Claude only writes SQL and replies; the app runs the SQL
        permission_mode="dontAsk",  # Nothing to approve when there are no tools
        setting_sources=[],  # Don't load any settings files
        max_budget_usd=0.50,  # Stop if one call would cost more than this
        output_format={"type": "json_schema", "schema": SqlReply.model_json_schema()},
        resume=SESSIONS.get(chat_id),
    )
    async for message in query(prompt=prompt, options=options):
        record_steps(turn, message)
        if isinstance(message, ResultMessage):
            SESSIONS[chat_id] = message.session_id
            if message.structured_output:
                out = SqlReply.model_validate(message.structured_output)
            _add_usage(turn, message)
            if message.is_error and not (out.sql or out.reply):
                out.reply = f"Claude stopped with an error: {message.result or message.subtype}"
        yield out


async def _run(sql: str) -> tuple[list[dict] | None, str]:
    """Run the query off the event loop; return (rows, "") or (None, the error to show Claude)."""
    if not READ_ONLY.match(sql):
        return None, "Only a single read-only SELECT (or WITH … SELECT) query is allowed."
    try:
        return await asyncio.to_thread(db.run, sql), ""
    except DBError as e:
        return None, str(e)


def _rows_prompt(rows: list[dict]) -> str:
    """Hand the rows back to Claude and ask for the answer, using only their numbers."""
    note = f" (only the first {db.MAX_ROWS} are shown; there may be more)" if len(rows) >= db.MAX_ROWS else ""
    return (
        f"The query returned {len(rows)} rows{note}:\n<rows>\n{json.dumps(rows, default=str)}\n</rows>\n"
        "Answer the manager's question in `reply` in plain language, using only numbers from these rows "
        "(rounded sensibly, with units). Leave `sql` empty unless the rows can't answer the question "
        "and a different query would."
    )


def _add_usage(turn: Answer, message: ResultMessage) -> None:
    """Add one Claude call's tokens and cost to the answer's total."""
    usage = message.usage or {}
    total = turn.usage or Usage()
    turn.usage = Usage(
        input_tokens=total.input_tokens
        + usage.get("input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0),
        output_tokens=total.output_tokens + usage.get("output_tokens", 0),
        cost_usd=total.cost_usd + (message.total_cost_usd or 0.0),
    )


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:90]
