"""Turn Claude's tool calls from the SDK into the steps the chat shows."""

import dataclasses
import re
from pathlib import Path

from claude_agent_sdk import AssistantMessage, ToolResultBlock, ToolUseBlock, UserMessage

from app.contract import OUTPUT_LIMIT, Answer, Step

# Tool calls the SDK makes for its own plumbing, such as returning output_format, aren't work to show.
HIDDEN_TOOLS = {"StructuredOutput"}


def record_steps(turn: Answer, message: object) -> None:
    """Log every SDK message for the message panel, and turn Claude's tool calls into steps."""
    turn.messages.append(_raw(message))
    if getattr(message, "parent_tool_use_id", None):
        return
    if isinstance(message, AssistantMessage):
        for block in message.content:
            if isinstance(block, ToolUseBlock) and block.name not in HIDDEN_TOOLS:
                turn.steps.append(_start(block))
    elif isinstance(message, UserMessage) and isinstance(message.content, list):
        for block in message.content:
            if isinstance(block, ToolResultBlock):
                step = next((s for s in turn.steps if s._tool_use_id == block.tool_use_id), None)
                if step:
                    _finish(step, block)


def _start(block: ToolUseBlock) -> Step:
    name, args = re.sub(r"^mcp__\w+?__", "", block.name), block.input
    if name in ("Agent", "Task"):
        name, label = "delegate", args.get("subagent_type", "agent")
    elif "file_path" in args:
        label = Path(args["file_path"]).name
    else:
        label = args.get("command") or args.get("pattern") or args.get("sql") or ", ".join(map(str, args.values()))
    step = Step(tool=name, input=_one_line(label), full_input=args)
    step._tool_use_id = block.id
    return step


def _finish(step: Step, block: ToolResultBlock) -> None:
    content = block.content
    text = content if isinstance(content, str) else "\n".join(c.get("text", "") for c in content or [])
    lines = [line for line in text.splitlines() if line.strip()]
    if block.is_error:
        result = _first_line(text)
    elif step.tool == "Read":
        result = f"{len(lines)} lines"
    elif step.tool in ("Write", "Edit"):
        result = "saved"
    elif step.tool == "Bash":
        result = lines[-1].strip("= ")[:100] if lines else "no output"
    elif step.tool == "delegate":
        # The SDK wraps a subagent's reply in a framing note; the reply itself starts after it.
        reply = [line for line in text.split("The report follows:", 1)[-1].splitlines() if line.strip()]
        result = reply[0].strip()[:100] if reply else "no reply"
    else:
        result = lines[0][:100] if lines else "nothing found"
    step.done(result, text, ok=not block.is_error)


def _raw(value: object) -> object:
    """Turn an SDK message into plain JSON, naming each message and block by its class."""
    if dataclasses.is_dataclass(value):
        return {"type": type(value).__name__} | {f.name: _raw(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _raw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_raw(v) for v in value]
    if isinstance(value, str):
        return value if len(value) <= OUTPUT_LIMIT else value[:OUTPUT_LIMIT] + "…"
    return value if isinstance(value, (int, float, bool, type(None))) else str(value)


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()[:90]


def _first_line(text: str) -> str:
    lines = [line for line in str(text).splitlines() if line.strip()]
    return lines[0].strip()[:100] if lines else "failed"
