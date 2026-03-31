"""
Context budgeting helpers for TeamBot.

This module keeps runtime budgeting deterministic and cheap:
- aggressively trims oversized tool results and stores full payloads on disk
- compacts old transcript segments into a synthetic summary message
- exposes approximate token accounting for routing and tests
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage


PROJECT_ROOT = Path(__file__).resolve().parents[1]
USER_FILES_DIR = PROJECT_ROOT / "data" / "user_files"

DEFAULT_TOOL_RESULT_CHAR_BUDGET = 6000
DEFAULT_TOOL_RESULT_ITEM_LIMIT = 1600
DEFAULT_CONTEXT_TOKEN_BUDGET = 12000
DEFAULT_RECENT_MESSAGE_COUNT = 10
DEFAULT_MAX_HISTORY_MESSAGES = 28


def approximate_token_count(text: str) -> int:
    normalized = (text or "").strip()
    if not normalized:
        return 0
    return max(1, len(normalized) // 4)


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _trim_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = max(120, limit // 2)
    tail = max(80, limit - head - 48)
    return (
        text[:head]
        + f"\n\n... [截断，原始长度 {len(text)} 字符] ...\n\n"
        + text[-tail:]
    )


def _tool_result_dir(user_id: str, session_id: str) -> Path:
    base = USER_FILES_DIR / (user_id or "anonymous") / "teambot_tool_results" / (session_id or "default")
    base.mkdir(parents=True, exist_ok=True)
    return base


def _store_tool_result(user_id: str, session_id: str, tool_name: str, tool_call_id: str, content: str) -> Path:
    key = hashlib.sha256(f"{tool_name}:{tool_call_id}:{content}".encode("utf-8")).hexdigest()[:16]
    safe_tool = tool_name or "tool"
    path = _tool_result_dir(user_id, session_id) / f"{safe_tool}-{tool_call_id or key}-{key}.txt"
    path.write_text(content, encoding="utf-8")
    return path


def budget_tool_messages(
    *,
    user_id: str,
    session_id: str,
    messages: list[BaseMessage],
    total_char_budget: int = DEFAULT_TOOL_RESULT_CHAR_BUDGET,
    item_char_limit: int = DEFAULT_TOOL_RESULT_ITEM_LIMIT,
) -> list[BaseMessage]:
    remaining_budget = max(0, total_char_budget)
    budgeted: list[BaseMessage] = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            budgeted.append(message)
            continue

        raw_text = _stringify(message.content)
        keep_inline = len(raw_text) <= item_char_limit and len(raw_text) <= remaining_budget
        if keep_inline:
            remaining_budget -= len(raw_text)
            budgeted.append(message)
            continue

        stored_path = _store_tool_result(
            user_id,
            session_id,
            getattr(message, "name", ""),
            getattr(message, "tool_call_id", ""),
            raw_text,
        )
        excerpt = _trim_text(raw_text, min(item_char_limit, 600))
        replacement = (
            f"[Tool result budgeted]\n"
            f"tool={getattr(message, 'name', '') or '(unknown)'}\n"
            f"saved_to={stored_path}\n\n"
            f"{excerpt}"
        )
        budgeted.append(
            ToolMessage(
                content=replacement,
                tool_call_id=getattr(message, "tool_call_id", ""),
                name=getattr(message, "name", ""),
            )
        )
        remaining_budget = max(0, remaining_budget - min(len(excerpt), item_char_limit))
    return budgeted


def _message_summary_line(message: BaseMessage, limit: int = 280) -> str:
    role = "assistant"
    if isinstance(message, HumanMessage):
        role = "user"
    elif isinstance(message, ToolMessage):
        role = f"tool:{getattr(message, 'name', '') or 'unknown'}"
    elif isinstance(message, SystemMessage):
        role = "system"
    text = _trim_text(_stringify(message.content).replace("\n", " "), limit)
    return f"- {role}: {text}"


def compact_history_messages(
    messages: list[BaseMessage],
    *,
    max_messages: int = DEFAULT_MAX_HISTORY_MESSAGES,
    preserve_recent: int = DEFAULT_RECENT_MESSAGE_COUNT,
    context_token_budget: int = DEFAULT_CONTEXT_TOKEN_BUDGET,
) -> list[BaseMessage]:
    if not messages:
        return messages

    def _estimated(messages_to_count: list[BaseMessage]) -> int:
        return sum(approximate_token_count(_stringify(msg.content)) for msg in messages_to_count)

    if len(messages) <= max_messages and _estimated(messages) <= context_token_budget:
        return messages

    recent_count = min(max(1, preserve_recent), len(messages))
    older = messages[:-recent_count]
    recent = messages[-recent_count:]
    if not older:
        return recent

    summary_lines = [
        "以下为早期对话的压缩摘要，仅保留任务关键上下文、已做尝试和结论：",
    ]
    for message in older[-max(4, max_messages):]:
        summary_lines.append(_message_summary_line(message))
    summary = SystemMessage(content="\n".join(summary_lines))
    compacted = [summary] + recent

    while len(compacted) > max_messages and len(compacted) > 2:
        compacted = [summary] + compacted[-(max_messages - 1):]

    while _estimated(compacted) > context_token_budget and len(compacted) > 2:
        compacted = [summary] + compacted[-(len(compacted) - 2):]

    return compacted


def render_runtime_context_block(
    *,
    workspace: str,
    plan: dict[str, Any] | None,
    todos: dict[str, Any] | None,
    verifications: list[dict[str, Any]] | None,
    pending_approvals: list[dict[str, Any]] | None,
) -> str:
    lines = ["【Runtime Context】", f"workspace: {workspace}"]
    if plan:
        lines.append(f"plan_status: {plan.get('status', 'active')}")
        if plan.get("title"):
            lines.append(f"plan_title: {plan['title']}")
        for item in plan.get("items", [])[:8]:
            lines.append(f"plan::{item.get('status', 'pending')}::{item.get('step', '')}")
    if todos:
        for item in todos.get("items", [])[:10]:
            lines.append(f"todo::{item.get('status', 'pending')}::{item.get('step', '')}")
    if verifications:
        for item in verifications[:5]:
            lines.append(
                f"verification::{item.get('status', '')}::{item.get('title', '')}::{_trim_text(item.get('details', ''), 120)}"
            )
    if pending_approvals:
        lines.append(f"pending_tool_approvals: {len(pending_approvals)}")
        for item in pending_approvals[:3]:
            lines.append(f"approval::{item.get('tool_name', '')}::{item.get('status', '')}")
    return "\n".join(lines)
