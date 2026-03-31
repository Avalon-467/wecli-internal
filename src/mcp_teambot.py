"""
MCP tools for TeamBot subagent orchestration.

This is a first-phase Claude-Code-inspired runtime:
- agent profiles with explicit tool boundaries
- persistent subagent metadata
- sync and background delegated execution
- follow-up messaging into existing subagent sessions
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import asdict
import json
import os
import uuid

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from teambot_profiles import (
    build_subagent_session_id,
    get_agent_profile,
    list_agent_profiles,
    slugify,
)
from teambot_permission_context import resolve_permission_request
from teambot_policy import get_tool_policy, run_tool_policy_hooks
from teambot_runtime_store import (
    create_run_record,
    delete_session_plan,
    delete_session_todos,
    get_latest_run_for_agent,
    get_session_plan,
    get_session_todos,
    list_recoverable_runs,
    list_tool_approvals as list_tool_approval_records,
    list_verification_records,
    save_session_plan,
    save_session_todos,
    update_run_status,
    upsert_run,
    add_verification_record,
)
from teambot_subagents import (
    create_subagent_record,
    get_subagent,
    get_subagent_by_name,
    get_subagent_by_session,
    list_subagents_for_user,
    update_subagent_metadata,
    update_subagent_status,
    upsert_subagent,
)
from teambot_workspace import describe_session_workspace


root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(dotenv_path=os.path.join(root_dir, "config", ".env"))

mcp = FastMCP("TeamBotAgents")

_AGENT_PORT = os.getenv("PORT_AGENT", "51200")
_INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "")
_AGENT_URL = f"http://127.0.0.1:{_AGENT_PORT}/v1/chat/completions"
_SYSTEM_TRIGGER_URL = f"http://127.0.0.1:{_AGENT_PORT}/system_trigger"
_SESSION_HISTORY_URL = f"http://127.0.0.1:{_AGENT_PORT}/session_history"
_CANCEL_URL = f"http://127.0.0.1:{_AGENT_PORT}/cancel"

_BACKGROUND_TASKS: dict[str, asyncio.Task] = {}


def _trim(text: str, limit: int = 1200) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n... (已截断，原始长度 {len(text)} 字符)"


def _new_run_id() -> str:
    return f"run-{uuid.uuid4().hex[:12]}"


def _ensure_internal_token() -> str:
    if not _INTERNAL_TOKEN:
        raise RuntimeError("系统未配置 INTERNAL_TOKEN，无法启用 TeamBot 子 Agent 调度。")
    return _INTERNAL_TOKEN


def _resolve_subagent_ref(username: str, agent_ref: str):
    ref = (agent_ref or "").strip()
    if not ref:
        return None

    record = get_subagent(ref, username)
    if record is not None:
        return record

    record = get_subagent_by_session(ref, username)
    if record is not None:
        return record

    record = get_subagent_by_name(ref, username)
    if record is not None:
        return record

    normalized = slugify(ref, "")
    if normalized and normalized != ref:
        return get_subagent_by_name(normalized, username)
    return None


def _build_agent_payload(
    content: str,
    session_id: str,
    agent_type: str,
    *,
    username: str,
    max_turns: int | None = None,
) -> dict:
    profile = get_agent_profile(agent_type, user_id=username)
    payload = {
        "model": f"teambot:{profile.agent_type}",
        "messages": [{"role": "user", "content": content}],
        "stream": False,
        "session_id": session_id,
    }
    if profile.allowed_tools is not None:
        payload["enabled_tools"] = list(profile.allowed_tools)
    if profile.preferred_model:
        payload["llm_override"] = {"model": profile.preferred_model}
    if max_turns is not None and max_turns > 0:
        payload["max_turns"] = max_turns
    return payload


def _active_background_task(agent_id: str) -> asyncio.Task | None:
    task = _BACKGROUND_TASKS.get(agent_id)
    if task is None or task.done():
        return None
    return task


def _schedule_background_run(
    *,
    run_id: str,
    username: str,
    agent_id: str,
    session_id: str,
    agent_type: str,
    agent_name: str,
    content: str,
    parent_session: str,
    timeout: int,
    max_turns: int | None = None,
) -> None:
    _BACKGROUND_TASKS[agent_id] = asyncio.create_task(
        _run_background_subagent(
            run_id=run_id,
            username=username,
            agent_id=agent_id,
            session_id=session_id,
            agent_type=agent_type,
            agent_name=agent_name,
            content=content,
            parent_session=parent_session,
            timeout=timeout,
            max_turns=max_turns,
        )
    )


async def _recover_background_runs(username: str = "") -> None:
    for run in list_recoverable_runs():
        if username and run.user_id != username:
            continue
        if _active_background_task(run.agent_id) is not None:
            continue
        record = get_subagent(run.agent_id, run.user_id)
        if record is None:
            update_run_status(
                run.run_id,
                run.user_id,
                status="failed",
                last_error="关联子 Agent 已不存在，无法恢复后台运行。",
                last_result="关联子 Agent 已不存在，无法恢复后台运行。",
            )
            continue
        _schedule_background_run(
            run_id=run.run_id,
            username=run.user_id,
            agent_id=run.agent_id,
            session_id=run.session_id,
            agent_type=run.agent_type,
            agent_name=record.name,
            content=run.input_text,
            parent_session=run.parent_session,
            timeout=run.timeout_seconds,
            max_turns=run.max_turns,
        )


async def _call_internal_subagent(
    *,
    username: str,
    session_id: str,
    agent_type: str,
    content: str,
    timeout: int,
    max_turns: int | None = None,
) -> str:
    token = _ensure_internal_token()
    payload = _build_agent_payload(
        content,
        session_id,
        agent_type,
        username=username,
        max_turns=max_turns,
    )
    headers = {
        "Authorization": f"Bearer {token}:{username}:{session_id}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(_AGENT_URL, headers=headers, json=payload)
        if response.status_code != 200:
            raise RuntimeError(f"内部子 Agent 调用失败 (HTTP {response.status_code}): {response.text[:500]}")
        data = response.json()
    choices = data.get("choices") or []
    if not choices:
        return json.dumps(data, ensure_ascii=False)[:1000]
    message = choices[0].get("message", {})
    return str(message.get("content") or "").strip()


async def _notify_parent_session(
    *,
    username: str,
    parent_session: str,
    agent_id: str,
    agent_type: str,
    agent_name: str,
    result: str,
    status: str = "completed",
) -> None:
    if not parent_session:
        return
    token = _ensure_internal_token()
    if status == "completed":
        header = "[子 Agent 完成]"
    elif status == "cancelled":
        header = "[子 Agent 已取消]"
    else:
        header = "[子 Agent 失败]"
    body = {
        "user_id": username,
        "session_id": parent_session,
        "text": (
            f"{header}\n"
            f"agent_id: {agent_id}\n"
            f"name: {agent_name}\n"
            f"type: {agent_type}\n\n"
            f"{_trim(result, 1600)}"
        ),
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            _SYSTEM_TRIGGER_URL,
            headers={"X-Internal-Token": token, "Content-Type": "application/json"},
            json=body,
        )
        response.raise_for_status()


async def _run_background_subagent(
    *,
    run_id: str,
    username: str,
    agent_id: str,
    session_id: str,
    agent_type: str,
    agent_name: str,
    content: str,
    parent_session: str,
    timeout: int,
    max_turns: int | None = None,
) -> None:
    result = ""
    try:
        update_run_status(
            run_id,
            username,
            status="running",
            attempt_delta=1,
            parent_session=parent_session,
        )
        update_subagent_status(agent_id, username, status="running")
        result = await _call_internal_subagent(
            username=username,
            session_id=session_id,
            agent_type=agent_type,
            content=content,
            timeout=timeout,
            max_turns=max_turns,
        )
        update_run_status(
            run_id,
            username,
            status="completed",
            last_result=result,
            last_error="",
        )
        update_subagent_status(agent_id, username, status="completed", last_result=result)
    except asyncio.CancelledError:
        cancelled_text = "子 Agent 已取消。"
        update_run_status(
            run_id,
            username,
            status="cancelled",
            last_result=cancelled_text,
            last_error="cancelled",
        )
        update_subagent_status(
            agent_id,
            username,
            status="cancelled",
            last_result=cancelled_text,
        )
        with contextlib.suppress(Exception):
            await _notify_parent_session(
                username=username,
                parent_session=parent_session,
                agent_id=agent_id,
                agent_type=agent_type,
                agent_name=agent_name,
                result=cancelled_text,
                status="cancelled",
            )
        raise
    except Exception as exc:
        error_text = f"子 Agent 运行失败: {exc}"
        update_run_status(
            run_id,
            username,
            status="failed",
            last_error=error_text,
            last_result=error_text,
        )
        update_subagent_status(
            agent_id,
            username,
            status="failed",
            last_result=error_text,
        )
        await _notify_parent_session(
            username=username,
            parent_session=parent_session,
            agent_id=agent_id,
            agent_type=agent_type,
            agent_name=agent_name,
            result=error_text,
            status="failed",
        )
    else:
        try:
            await _notify_parent_session(
                username=username,
                parent_session=parent_session,
                agent_id=agent_id,
                agent_type=agent_type,
                agent_name=agent_name,
                result=result,
                status="completed",
            )
        except Exception as exc:
            update_subagent_status(
                agent_id,
                username,
                status="completed",
                last_result=f"{result}\n\n[系统提示] 父会话回调通知失败: {exc}",
            )
    finally:
        _BACKGROUND_TASKS.pop(agent_id, None)


async def _cancel_internal_subagent(
    *,
    username: str,
    session_id: str,
) -> bool:
    token = _ensure_internal_token()
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            _CANCEL_URL,
            headers={"X-Internal-Token": token, "Content-Type": "application/json"},
            json={"user_id": username, "session_id": session_id},
        )
        if response.status_code != 200:
            raise RuntimeError(f"取消子 Agent 失败 (HTTP {response.status_code}): {response.text[:500]}")
        data = response.json()
    return bool(data.get("cancelled"))


@mcp.tool()
async def list_teambot_agent_profiles(username: str = "") -> str:
    """
    列出 TeamBot 内置子 Agent 类型及其工具能力边界。

    这一步适合在委派任务前先调用，用于选择合适的 agent_type。
    username 由系统自动注入，无需手动传递。
    """
    lines = ["🤖 TeamBot 可用子 Agent Profiles:\n"]
    for profile in list_agent_profiles(username):
        tools = ", ".join(profile.allowed_tools or ())
        lines.append(f"- {profile.agent_type} / {profile.display_name}")
        lines.append(f"  定位: {profile.description}")
        lines.append(f"  默认执行: {'后台' if profile.background_default else '前台'}")
        lines.append(f"  工具: {tools or '全部工具'}")
        lines.append(f"  max_turns: {profile.max_turns or '未限制'}")
        if profile.definition_path:
            lines.append(f"  source: {profile.source} ({profile.definition_path})")
        else:
            lines.append(f"  source: {profile.source}")
    lines.append("\n推荐流程：先选 profile，再用 spawn_subagent 创建或继续一个子 Agent。")
    return "\n".join(lines)


@mcp.tool()
async def spawn_subagent(
    username: str,
    task: str,
    agent_type: str = "general",
    name: str = "",
    description: str = "",
    wait: bool | None = None,
    parent_session: str = "",
    timeout: int = 300,
    max_turns: int | None = None,
    workspace_mode: str = "isolated",
    workspace_root: str = "",
    cwd: str = "",
    remote: str = "",
) -> str:
    """
    创建或继续一个 TeamBot 子 Agent 来处理独立任务。

    适用场景：
    - 调研、规划、实现、审查、验证等可分工的子任务
    - 需要保持独立上下文，而不想把全部中间过程塞回主会话

    Args:
        username: 当前用户（系统自动注入）
        task: 委派给子 Agent 的任务
        agent_type: 子 Agent 类型，如 general/research/planner/coder/reviewer/verifier
        name: 可选名称；若名称已存在，则继续该子 Agent 的既有会话
        description: 对这次子任务的简短描述
        wait: True=同步等待结果；False=后台执行并异步通知父会话
        parent_session: 当前父会话 ID（系统自动注入）
        timeout: 最长等待秒数
    """
    await _recover_background_runs(username)
    safe_name = slugify(name, "")
    requested_profile = get_agent_profile(agent_type, user_id=username)
    existing = get_subagent_by_name(safe_name, username) if safe_name else None
    if existing:
        if existing.agent_type != requested_profile.agent_type:
            return (
                f"❌ 已存在同名子 Agent: {existing.name}\n"
                f"现有类型: {existing.agent_type}\n"
                f"请求类型: {requested_profile.agent_type}\n\n"
                "同名子 Agent 会被视为继续原会话。若要新建不同角色，请换一个 name。"
            )
        agent_id = existing.agent_id
        session_id = existing.session_id
        profile = get_agent_profile(existing.agent_type, user_id=username)
        record = existing
        new_parent_session = parent_session or record.parent_session
        new_description = description or record.description
        updated = update_subagent_metadata(
            agent_id,
            username,
            description=new_description,
            parent_session=new_parent_session,
            workspace_mode=workspace_mode or existing.workspace_mode,
            workspace_root=workspace_root or existing.workspace_root,
            cwd=cwd or existing.cwd,
            remote=remote or existing.remote,
        )
        if updated is not None:
            record = updated
        mode_label = "继续已有"
    else:
        profile = requested_profile
        agent_id = safe_name or uuid.uuid4().hex[:8]
        session_id = build_subagent_session_id(profile.agent_type, agent_id)
        record = create_subagent_record(
            agent_id=agent_id,
            user_id=username,
            session_id=session_id,
            agent_type=profile.agent_type,
            name=safe_name or agent_id,
            description=description or task[:80],
            parent_session=parent_session,
            workspace_mode=workspace_mode or "isolated",
            workspace_root=workspace_root,
            cwd=cwd,
            remote=remote,
            status="idle",
        )
        upsert_subagent(record)
        mode_label = "新建"

    effective_parent_session = record.parent_session or parent_session
    effective_wait = wait if wait is not None else (not profile.background_default)

    if _active_background_task(agent_id) is not None:
        return (
            f"⏳ 子 Agent {record.name} ({agent_id}) 正在后台运行中。\n"
            "请先等待完成，或稍后用 list_subagents / get_subagent_history 查看状态。"
        )

    run_id = _new_run_id()
    run_record = create_run_record(
        run_id=run_id,
        user_id=username,
        agent_id=agent_id,
        session_id=session_id,
        parent_session=effective_parent_session,
        agent_type=profile.agent_type,
        title=description or task[:80],
        input_text=task,
        status="running" if effective_wait else "queued",
        timeout_seconds=timeout,
        max_turns=max_turns,
        wait_mode=effective_wait,
    )
    upsert_run(run_record)

    if effective_wait:
        update_subagent_status(agent_id, username, status="running")
        try:
            result = await _call_internal_subagent(
                username=username,
                session_id=session_id,
                agent_type=profile.agent_type,
                content=task,
                timeout=timeout,
                max_turns=max_turns,
            )
            update_run_status(
                run_id,
                username,
                status="completed",
                last_result=result,
                attempt_delta=1,
                parent_session=effective_parent_session,
            )
            update_subagent_status(agent_id, username, status="completed", last_result=result)
            return (
                f"✅ {mode_label}子 Agent 完成\n"
                f"run_id: {run_id}\n"
                f"agent_id: {agent_id}\n"
                f"name: {record.name}\n"
                f"type: {profile.agent_type}\n"
                f"session_id: {session_id}\n\n"
                f"{_trim(result, 2000)}"
            )
        except Exception as exc:
            error_text = f"子 Agent 执行失败: {exc}"
            update_run_status(
                run_id,
                username,
                status="failed",
                last_error=error_text,
                last_result=error_text,
                attempt_delta=1,
                parent_session=effective_parent_session,
            )
            update_subagent_status(
                agent_id,
                username,
                status="failed",
                last_result=error_text,
            )
            return (
                f"❌ 子 Agent 执行失败\n"
                f"run_id: {run_id}\n"
                f"agent_id: {agent_id}\n"
                f"type: {profile.agent_type}\n"
                f"error: {exc}"
            )

    _schedule_background_run(
        run_id=run_id,
        username=username,
        agent_id=agent_id,
        session_id=session_id,
        agent_type=profile.agent_type,
        agent_name=record.name,
        content=task,
        parent_session=effective_parent_session,
        timeout=timeout,
        max_turns=max_turns,
    )
    update_subagent_status(agent_id, username, status="queued")
    return (
        f"🚀 {mode_label}子 Agent 已转后台运行\n"
        f"run_id: {run_id}\n"
        f"agent_id: {agent_id}\n"
        f"name: {record.name}\n"
        f"type: {profile.agent_type}\n"
        f"session_id: {session_id}\n"
        f"parent_session: {effective_parent_session or '(none)'}\n\n"
        f"workspace: {describe_session_workspace(username, session_id, explicit_cwd=record.cwd)}\n\n"
        "可稍后使用 list_subagents 查看状态，或用 send_subagent_message 继续与它协作。"
    )


@mcp.tool()
async def list_subagents(username: str) -> str:
    """
    列出当前用户已创建的 TeamBot 子 Agent 会话。

    username 由系统自动注入，无需手动传递。
    """
    await _recover_background_runs(username)
    records = list_subagents_for_user(username)
    if not records:
        return "📭 当前还没有任何 TeamBot 子 Agent。"

    lines = [f"📋 用户 {username} 的子 Agent 列表:\n"]
    for record in records:
        task = _active_background_task(record.agent_id)
        runtime_status = "running" if task else record.status
        latest_run = get_latest_run_for_agent(username, record.agent_id)
        if runtime_status in {"queued", "running"} and task is None:
            runtime_status = "stale"
        lines.append(
            f"- {record.name} ({record.agent_id})\n"
            f"  type: {record.agent_type}\n"
            f"  session_id: {record.session_id}\n"
            f"  status: {runtime_status}\n"
            f"  workspace: {describe_session_workspace(username, record.session_id, explicit_cwd=record.cwd)}\n"
            f"  latest_run: {latest_run.run_id if latest_run else '(none)'} / {latest_run.status if latest_run else '(none)'}\n"
            f"  updated_at: {record.updated_at}\n"
            f"  last_result: {_trim(record.last_result, 240) or '(暂无)'}"
        )
    return "\n".join(lines)


@mcp.tool()
async def send_subagent_message(
    username: str,
    agent_ref: str,
    content: str,
    wait: bool | None = None,
    source_session: str = "",
    timeout: int = 300,
    max_turns: int | None = None,
) -> str:
    """
    向一个已存在的子 Agent 继续发送消息。

    agent_ref 可以是 agent_id、session_id，也可以是创建时使用的 name。
    source_session 由系统自动注入，用于后台回调通知。
    """
    await _recover_background_runs(username)
    record = _resolve_subagent_ref(username, agent_ref)
    if record is None:
        return f"❌ 未找到子 Agent: {agent_ref}"

    if source_session and source_session != record.parent_session:
        updated = update_subagent_metadata(
            record.agent_id,
            username,
            parent_session=source_session,
        )
        if updated is not None:
            record = updated

    if _active_background_task(record.agent_id) is not None:
        return (
            f"⏳ 子 Agent {record.name} ({record.agent_id}) 仍在后台运行中，"
            "请等待其完成后再继续发送消息。"
        )

    profile = get_agent_profile(record.agent_type, user_id=username)
    effective_wait = wait if wait is not None else (not profile.background_default)

    run_id = _new_run_id()
    run_record = create_run_record(
        run_id=run_id,
        user_id=username,
        agent_id=record.agent_id,
        session_id=record.session_id,
        parent_session=source_session or record.parent_session,
        agent_type=record.agent_type,
        title=content[:80],
        input_text=content,
        status="running" if effective_wait else "queued",
        timeout_seconds=timeout,
        max_turns=max_turns,
        wait_mode=effective_wait,
    )
    upsert_run(run_record)

    if effective_wait:
        update_subagent_status(record.agent_id, username, status="running")
        try:
            result = await _call_internal_subagent(
                username=username,
                session_id=record.session_id,
                agent_type=record.agent_type,
                content=content,
                timeout=timeout,
                max_turns=max_turns,
            )
            update_run_status(
                run_id,
                username,
                status="completed",
                last_result=result,
                attempt_delta=1,
                parent_session=source_session or record.parent_session,
            )
            update_subagent_status(record.agent_id, username, status="completed", last_result=result)
            return (
                f"✅ 子 Agent 已回复\n"
                f"run_id: {run_id}\n"
                f"agent_id: {record.agent_id}\n"
                f"name: {record.name}\n"
                f"type: {record.agent_type}\n\n"
                f"{_trim(result, 2000)}"
            )
        except Exception as exc:
            error_text = f"子 Agent 续聊失败: {exc}"
            update_run_status(
                run_id,
                username,
                status="failed",
                last_error=error_text,
                last_result=error_text,
                attempt_delta=1,
                parent_session=source_session or record.parent_session,
            )
            update_subagent_status(
                record.agent_id,
                username,
                status="failed",
                last_result=error_text,
            )
            return f"❌ 子 Agent 续聊失败: {exc}\nrun_id: {run_id}"

    _schedule_background_run(
        run_id=run_id,
        username=username,
        agent_id=record.agent_id,
        session_id=record.session_id,
        agent_type=record.agent_type,
        agent_name=record.name,
        content=content,
        parent_session=source_session or record.parent_session,
        timeout=timeout,
        max_turns=max_turns,
    )
    update_subagent_status(record.agent_id, username, status="queued")
    return (
        f"🚀 子 Agent 已收到后台续聊任务\n"
        f"run_id: {run_id}\n"
        f"agent_id: {record.agent_id}\n"
        f"name: {record.name}\n"
        f"type: {record.agent_type}"
    )


@mcp.tool()
async def get_subagent_history(
    username: str,
    agent_ref: str,
    limit: int = 12,
) -> str:
    """
    读取某个子 Agent 最近的对话记录。

    适合查看它已经做了什么，而不是把整个历史都拉进主上下文。
    """
    await _recover_background_runs(username)
    record = _resolve_subagent_ref(username, agent_ref)
    if record is None:
        return f"❌ 未找到子 Agent: {agent_ref}"

    token = _ensure_internal_token()
    payload = {"user_id": username, "session_id": record.session_id}
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            _SESSION_HISTORY_URL,
            headers={"X-Internal-Token": token, "Content-Type": "application/json"},
            json=payload,
        )
        if response.status_code != 200:
            return f"❌ 读取子 Agent 历史失败 (HTTP {response.status_code}): {response.text[:500]}"
        data = response.json()

    messages = data.get("messages") or []
    messages = messages[-max(1, min(limit, 50)) :]
    if not messages:
        return f"📭 子 Agent {record.name} ({record.agent_id}) 还没有历史消息。"

    lines = [
        f"🧵 子 Agent 历史\n"
        f"agent_id: {record.agent_id}\n"
        f"name: {record.name}\n"
        f"type: {record.agent_type}\n"
        f"session_id: {record.session_id}\n"
    ]
    for msg in messages:
        role = msg.get("role", "unknown")
        content = _trim(str(msg.get("content") or ""), 400)
        if msg.get("tool_calls"):
            tool_names = ", ".join(tc.get("name", "") for tc in msg.get("tool_calls", []))
            lines.append(f"[{role}] {content}\n  tool_calls: {tool_names}")
        else:
            lines.append(f"[{role}] {content}")
    return "\n".join(lines)


@mcp.tool()
async def cancel_subagent(
    username: str,
    agent_ref: str,
    source_session: str = "",
) -> str:
    """
    取消一个正在运行中的 TeamBot 子 Agent。

    agent_ref 可以是 agent_id、session_id，或创建时指定的 name。
    """
    await _recover_background_runs(username)
    record = _resolve_subagent_ref(username, agent_ref)
    if record is None:
        return f"❌ 未找到子 Agent: {agent_ref}"

    latest_run = get_latest_run_for_agent(username, record.agent_id)
    if latest_run is not None and latest_run.status in {"queued", "running"}:
        update_run_status(
            latest_run.run_id,
            username,
            status="cancelling",
            last_error="cancel requested",
        )

    background_task = _active_background_task(record.agent_id)
    had_background_task = background_task is not None
    if background_task is not None:
        background_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await background_task

    cancelled = False
    try:
        cancelled = await _cancel_internal_subagent(
            username=username,
            session_id=record.session_id,
        )
    except Exception as exc:
        update_subagent_status(
            record.agent_id,
            username,
            status="failed",
            last_result=f"取消子 Agent 失败: {exc}",
        )
        return f"❌ 取消子 Agent 失败: {exc}"

    updated = update_subagent_status(
        record.agent_id,
        username,
        status="cancelled",
        last_result="子 Agent 已取消。",
    ) or record
    if latest_run is not None:
        update_run_status(
            latest_run.run_id,
            username,
            status="cancelled",
            last_result="子 Agent 已取消。",
            last_error="cancelled",
        )

    if not had_background_task and (source_session or updated.parent_session):
        with contextlib.suppress(Exception):
            await _notify_parent_session(
                username=username,
                parent_session=source_session or updated.parent_session,
                agent_id=updated.agent_id,
                agent_type=updated.agent_type,
                agent_name=updated.name,
                result="子 Agent 已取消。",
                status="cancelled",
            )

    return (
        f"🛑 子 Agent 已取消\n"
        f"run_id: {latest_run.run_id if latest_run else '(none)'}\n"
        f"agent_id: {updated.agent_id}\n"
        f"name: {updated.name}\n"
        f"type: {updated.agent_type}\n"
        f"session_id: {updated.session_id}\n"
        f"cancelled_runtime: {'yes' if cancelled else 'no'}"
    )


@mcp.tool()
async def write_session_plan(
    username: str,
    title: str,
    items: list[dict] | None = None,
    source_session: str = "",
    status: str = "active",
) -> str:
    session_id = source_session or "default"
    save_session_plan(
        username,
        session_id,
        title=title,
        status=status,
        items=items or [],
    )
    plan = get_session_plan(username, session_id) or {"items": []}
    return (
        f"✅ 会话计划已更新\n"
        f"session_id: {session_id}\n"
        f"title: {plan.get('title', '')}\n"
        f"status: {plan.get('status', 'active')}\n"
        f"items: {len(plan.get('items', []))}"
    )


@mcp.tool()
async def read_session_plan(username: str, source_session: str = "") -> str:
    session_id = source_session or "default"
    plan = get_session_plan(username, session_id)
    if plan is None:
        return f"📭 当前会话 {session_id} 还没有计划。"
    lines = [
        f"🗺️ 当前计划\nsession_id: {session_id}\ntitle: {plan.get('title', '')}\nstatus: {plan.get('status', 'active')}"
    ]
    for item in plan.get("items", []):
        lines.append(f"- [{item.get('status', 'pending')}] {item.get('step', '')}")
    return "\n".join(lines)


@mcp.tool()
async def clear_session_plan(username: str, source_session: str = "") -> str:
    session_id = source_session or "default"
    deleted = delete_session_plan(username, session_id)
    if deleted:
        return f"🧹 已清除会话计划: {session_id}"
    return f"📭 会话 {session_id} 没有可清除的计划。"


@mcp.tool()
async def write_session_todos(
    username: str,
    items: list[dict] | None = None,
    source_session: str = "",
) -> str:
    session_id = source_session or "default"
    save_session_todos(username, session_id, items=items or [])
    todos = get_session_todos(username, session_id) or {"items": []}
    return f"✅ Todo 已更新\nsession_id: {session_id}\nitems: {len(todos.get('items', []))}"


@mcp.tool()
async def read_session_todos(username: str, source_session: str = "") -> str:
    session_id = source_session or "default"
    todos = get_session_todos(username, session_id)
    if todos is None:
        return f"📭 当前会话 {session_id} 还没有 todo 列表。"
    lines = [f"📌 当前 Todo\nsession_id: {session_id}"]
    for item in todos.get("items", []):
        lines.append(f"- [{item.get('status', 'pending')}] {item.get('step', '')}")
    return "\n".join(lines)


@mcp.tool()
async def clear_session_todos(username: str, source_session: str = "") -> str:
    session_id = source_session or "default"
    deleted = delete_session_todos(username, session_id)
    if deleted:
        return f"🧹 已清除会话 Todo: {session_id}"
    return f"📭 会话 {session_id} 没有可清除的 Todo。"


@mcp.tool()
async def record_verification(
    username: str,
    title: str,
    status: str = "passed",
    details: str = "",
    source_session: str = "",
) -> str:
    session_id = source_session or "default"
    verification_id = f"verify-{uuid.uuid4().hex[:10]}"
    add_verification_record(
        username,
        session_id,
        verification_id=verification_id,
        title=title,
        status=status,
        details=details,
    )
    return (
        f"✅ 已记录验证结果\n"
        f"verification_id: {verification_id}\n"
        f"session_id: {session_id}\n"
        f"status: {status}"
    )


@mcp.tool()
async def list_verifications(username: str, source_session: str = "", limit: int = 10) -> str:
    session_id = source_session or "default"
    items = list_verification_records(username, session_id, limit=max(1, min(limit, 20)))
    if not items:
        return f"📭 当前会话 {session_id} 暂无验证记录。"
    lines = [f"🧪 验证记录\nsession_id: {session_id}"]
    for item in items:
        lines.append(
            f"- {item.get('verification_id', '')} [{item.get('status', '')}] {item.get('title', '')}\n"
            f"  {_trim(item.get('details', ''), 200)}"
        )
    return "\n".join(lines)


@mcp.tool()
async def run_verification(
    username: str,
    task: str,
    context: str = "",
    source_session: str = "",
    timeout: int = 300,
) -> str:
    verification_task = task.strip() or "验证当前实现"
    prompt = verification_task
    if context.strip():
        prompt += f"\n\n需要重点验证的上下文：\n{context.strip()}"
    result = await spawn_subagent(
        username=username,
        task=prompt,
        agent_type="verifier",
        wait=True,
        parent_session=source_session,
        timeout=timeout,
    )
    status = "failed" if result.startswith("❌") else "completed"
    add_verification_record(
        username,
        source_session or "default",
        verification_id=f"verify-{uuid.uuid4().hex[:10]}",
        title=verification_task[:120],
        status=status,
        details=result,
    )
    return result


@mcp.tool()
async def list_tool_approvals(
    username: str,
    source_session: str = "",
    status: str = "pending",
    limit: int = 20,
) -> str:
    session_id = source_session or None
    approvals = list_tool_approval_records(
        username,
        session_id,
        status=(status or "").strip().lower() or None,
        limit=max(1, min(limit, 50)),
    )
    if not approvals:
        return "📭 当前没有匹配的 tool approval 请求。"
    lines = ["🪪 Tool Approval 列表"]
    for approval in approvals:
        lines.append(
            f"- {approval.approval_id}\n"
            f"  session_id: {approval.session_id}\n"
            f"  tool: {approval.tool_name}\n"
            f"  status: {approval.status}\n"
            f"  reason: {_trim(approval.request_reason, 160)}"
        )
    return "\n".join(lines)


@mcp.tool()
async def resolve_tool_approval(
    username: str,
    approval_id: str,
    action: str = "approve",
    reason: str = "",
    remember: bool = False,
    source_session: str = "",
) -> str:
    normalized_action = "approved" if (action or "").strip().lower() in {"approve", "approved", "allow"} else "denied"
    approval = resolve_permission_request(
        user_id=username,
        approval_id=approval_id,
        action=normalized_action,
        reason=reason,
        remember=remember,
    )
    if approval is None:
        return f"❌ 未找到 tool approval: {approval_id}"
    try:
        policy = get_tool_policy(username)
        run_tool_policy_hooks(
            policy,
            event="permission_resolved",
            user_id=username,
            session_id=source_session or approval.session_id,
            tool_name=approval.tool_name,
            args=json.loads(approval.args_json or "{}"),
            result={
                "approval_id": approval.approval_id,
                "status": approval.status,
                "remember": remember,
            },
        )
    except Exception:
        pass
    return (
        f"✅ Tool approval 已处理\n"
        f"approval_id: {approval.approval_id}\n"
        f"tool: {approval.tool_name}\n"
        f"status: {approval.status}\n"
        f"remember: {'yes' if remember else 'no'}"
    )


if __name__ == "__main__":
    mcp.run()
