"""Answer one question from the chat: Claude explores the warehouse with MCP tools and answers in text.

The Day 3 version (Claude writes SQL, the app runs it) is kept in agent/answer_day3.py.
"""

import json
from collections.abc import AsyncIterator
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, ToolResultBlock, UserMessage, query

from agent.charts import pick_chart
from agent.guardrails import check_question, log_decision
from agent.mcp_server import SERVER_NAME, TOOL_NAMES, WAREHOUSE, current_date
from agent.prompts import SYSTEM_PROMPT
from app.contract import Answer, Step, Usage
from app.steps import record_steps

ROOT = Path(__file__).resolve().parent.parent

# Each chat continues its own Claude session, so follow-up questions keep their context.
SESSIONS: dict[str, str] = {}

# A "why" question takes ~6–10 tool calls; this leaves room to recover from errors.
MAX_TURNS = 15
# Raised from 0.50: a multi-query investigation re-sends the prompt and results on every turn.
MAX_BUDGET_USD = 1.00

STOPPED = {
    "error_max_turns": f"I stopped after {MAX_TURNS} steps without finishing.",
    "error_max_budget_usd": f"I stopped because this question reached the ${MAX_BUDGET_USD:.2f} cost limit.",
}


async def answer(question: str, chat_id: str, user: str) -> AsyncIterator[Answer]:
    """Yield the answer as it grows; the UI redraws on every yield."""
    turn = Answer()

    # Guardrail, enforced in code: a refused question never reaches the agent or the warehouse.
    step = Step(tool="check question", input=_one_line(question), by="app")
    turn.steps.append(step)
    yield turn
    refused, cost = await check_question(question)
    log_decision("question", question, refused)
    turn.usage = Usage(cost_usd=cost)
    step.done(f"refused: {refused}" if refused else "allowed", ok=not refused)
    if refused:
        turn.blocked = refused
        turn.text = (
            "Sorry, I can't help with that. I answer questions about the store's sales, stock, stores and "
            "items, for example \"What were net sales last month?\""
        )
        yield turn
        return

    options = ClaudeAgentOptions(
        cwd=str(ROOT),
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={SERVER_NAME: WAREHOUSE},
        tools=[],  # No built-in tools (no Bash, Read, Write…): only the warehouse tools below
        allowed_tools=TOOL_NAMES,  # Run the warehouse tools without asking
        permission_mode="dontAsk",  # Anything not allowed is denied, never prompted
        setting_sources=[],  # Don't load any settings files
        max_turns=MAX_TURNS,
        max_budget_usd=MAX_BUDGET_USD,
        resume=SESSIONS.get(chat_id),
    )
    async for message in query(prompt=question, options=options):
        record_steps(turn, message)
        _record_query(turn, message)
        if isinstance(message, ResultMessage):
            SESSIONS[chat_id] = message.session_id
            _add_usage(turn, message)
            turn.chart = await _chart(turn)
            if message.is_error:
                stopped = STOPPED.get(message.subtype, f"Claude stopped with an error: {message.subtype}")
                turn.text = f"{message.result}\n\n{stopped}" if message.result else stopped
            else:
                turn.text = message.result or ""
        yield turn


def _record_query(turn: Answer, message: object) -> None:
    """Show the last successful run_sql query and its rows in the UI's SQL and table panels."""
    if not isinstance(message, UserMessage) or not isinstance(message.content, list):
        return
    for block in message.content:
        if not isinstance(block, ToolResultBlock) or block.is_error:
            continue
        step = next((s for s in turn.steps if s._tool_use_id == block.tool_use_id), None)
        if not step or step.tool != "run_sql":
            continue
        content = block.content
        text = content if isinstance(content, str) else "\n".join(c.get("text", "") for c in content or [])
        # run_sql answers "N rows" on the first line and the JSON rows on the second.
        lines = text.split("\n", 2)
        try:
            turn.rows = json.loads(lines[1])
        except (IndexError, ValueError):
            continue
        turn.sql = step.full_input.get("sql", "")


async def _chart(turn: Answer):
    """Pick a chart for the rows; a line chart needs the latest sales day to mark a partial last month."""
    latest = _latest_sales_date(turn)
    chart = pick_chart(turn.rows, latest)
    if chart and chart.type == "line" and latest is None:
        # Claude didn't ask for the date this time; fetch it with the same tool (one small query).
        result = await current_date.handler({})
        if not result["is_error"]:
            chart = pick_chart(turn.rows, json.loads(result["content"][0]["text"]).get("latest_sales_date"))
    return chart


def _latest_sales_date(turn: Answer) -> str | None:
    """The latest loaded sales day, if Claude called current_date (used to mark a partial last month)."""
    for step in turn.steps:
        if step.tool == "current_date" and step.ok:
            try:
                return json.loads(step.full_output).get("latest_sales_date")
            except (ValueError, AttributeError):
                return None
    return None


def _one_line(text: str) -> str:
    return " ".join(text.split())[:90]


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
