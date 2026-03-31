"""
Small pure helpers for TeamBot delegated runtime behavior.
"""

from __future__ import annotations


def resolve_max_turns(
    requested_max_turns: int | None,
    profile_max_turns: int | None,
) -> int | None:
    if isinstance(requested_max_turns, int) and requested_max_turns > 0:
        return requested_max_turns
    if isinstance(profile_max_turns, int) and profile_max_turns > 0:
        return profile_max_turns
    return None


def should_stop_for_turn_limit(
    next_turn_count: int,
    max_turns: int | None,
    tool_calls: list[dict] | None,
    internal_tool_names: set[str] | frozenset[str],
) -> bool:
    if max_turns is None or next_turn_count < max_turns:
        return False
    if not tool_calls:
        return False
    for tool_call in tool_calls:
        if tool_call.get("name") not in internal_tool_names:
            return False
    return True


def build_turn_limit_message(
    content_text: str,
    max_turns: int,
) -> str:
    content_text = (content_text or "").strip()
    limit_text = (
        f"已达到该 Agent 的最大执行轮次限制 max_turns={max_turns}。"
        "请先总结当前进展和阻塞点，不要继续调用更多内部工具。"
    )
    if not content_text:
        return limit_text
    return f"{content_text}\n\n{limit_text}"
