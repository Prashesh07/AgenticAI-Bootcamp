"""Answer one question from the chat by running Claude through the Agent SDK."""

from collections.abc import AsyncIterator
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from agent.prompts import SYSTEM_PROMPT
from agent.reply import SqlReply
from app.contract import Answer, Usage
from app.steps import record_steps

ROOT = Path(__file__).resolve().parent.parent

# Each chat continues its own Claude session, so follow-up questions keep their context.
SESSIONS: dict[str, str] = {}


async def answer(question: str, chat_id: str, user: str) -> AsyncIterator[Answer]:
    """Yield the answer as it grows; the UI redraws on every yield."""
    turn = Answer()
    out = SqlReply()
    options = ClaudeAgentOptions(
        cwd=str(ROOT),
        system_prompt=SYSTEM_PROMPT,
        tools=[],  # No tools: Claude just thinks and replies
        permission_mode="dontAsk",  # Nothing to approve when there are no tools
        setting_sources=[],  # Don't load any settings files
        max_budget_usd=0.50,  # Stop if the answer would cost more than this
        output_format={"type": "json_schema", "schema": SqlReply.model_json_schema()},
        resume=SESSIONS.get(chat_id),
    )
    async for message in query(prompt=question, options=options):
        record_steps(turn, message)
        if isinstance(message, ResultMessage):
            SESSIONS[chat_id] = message.session_id
            if message.structured_output:
                out = SqlReply.model_validate(message.structured_output)
            usage = message.usage or {}
            turn.usage = Usage(
                input_tokens=usage.get("input_tokens", 0)
                + usage.get("cache_read_input_tokens", 0)
                + usage.get("cache_creation_input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cost_usd=message.total_cost_usd or 0.0,
            )
            if message.is_error and not (out.sql or out.reply):
                out.reply = f"Claude stopped with an error: {message.result or message.subtype}"
        yield turn

    if out.sql:
        turn.text = f"{out.explanation or ''}\n\n```sql\n{out.sql.strip()}\n```".strip()
    else:
        turn.text = out.reply or ""
    yield turn
