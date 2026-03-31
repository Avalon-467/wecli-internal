from __future__ import annotations

from typing import Any, Callable

from fastapi import HTTPException

from teambot_models import (
    TeamBotApprovalResolutionRequest,
    TeamBotPlanUpdateRequest,
    TeamBotSessionRuntimeRequest,
    TeamBotSubagentHistoryRequest,
    TeamBotSubagentRefRequest,
    TeamBotTodoUpdateRequest,
    TeamBotToolPolicyUpdateRequest,
    TeamBotVerificationCreateRequest,
)
from teambot_permission_context import resolve_permission_request
from teambot_policy import get_tool_policy, save_tool_policy_config, serialize_tool_policy
from teambot_profiles import slugify
from teambot_runtime_store import (
    add_verification_record,
    delete_session_plan,
    delete_session_todos,
    get_latest_run_for_agent,
    get_session_plan,
    get_session_todos,
    list_tool_approvals,
    list_verification_records,
    save_session_plan,
    save_session_todos,
    update_run_status,
)
from teambot_subagents import (
    SubagentRecord,
    get_subagent,
    get_subagent_by_name,
    get_subagent_by_session,
    list_subagents_for_user,
    update_subagent_status,
)
from teambot_workspace import describe_session_workspace


class TeamBotService:
    """Runtime APIs for TeamBot subagent registry and tool policy."""

    def __init__(
        self,
        *,
        agent: Any,
        verify_auth_or_token: Callable[[str, str, str | None], None],
        extract_text: Callable[[Any], str],
    ):
        self.agent = agent
        self.verify_auth_or_token = verify_auth_or_token
        self.extract_text = extract_text

    @staticmethod
    def _resolve_subagent_ref(user_id: str, agent_ref: str) -> SubagentRecord | None:
        ref = (agent_ref or "").strip()
        if not ref:
            return None

        record = get_subagent(ref, user_id)
        if record is not None:
            return record

        record = get_subagent_by_session(ref, user_id)
        if record is not None:
            return record

        record = get_subagent_by_name(ref, user_id)
        if record is not None:
            return record

        normalized = slugify(ref, "")
        if normalized and normalized != ref:
            return get_subagent_by_name(normalized, user_id)
        return None

    def _runtime_status_for(self, user_id: str, record: SubagentRecord) -> str:
        thread_id = f"{user_id}#{record.session_id}"
        status_map = self.agent.get_all_thread_status(thread_id)
        active_keys = set(self.agent.list_active_task_keys(thread_id))
        if thread_id in active_keys:
            return "running"
        info = status_map.get(thread_id)
        if info and info.get("busy"):
            return "running"
        if record.status in {"queued", "running"}:
            return "stale"
        return record.status

    async def list_subagents(self, user_id: str, password: str, x_internal_token: str | None):
        self.verify_auth_or_token(user_id, password, x_internal_token)
        records = list_subagents_for_user(user_id)
        subagents = []
        for record in records:
            latest_run = get_latest_run_for_agent(user_id, record.agent_id)
            subagents.append(
                {
                    "agent_id": record.agent_id,
                    "name": record.name,
                    "session_id": record.session_id,
                    "agent_type": record.agent_type,
                    "description": record.description,
                    "parent_session": record.parent_session,
                    "status": self._runtime_status_for(user_id, record),
                    "stored_status": record.status,
                    "updated_at": record.updated_at,
                    "created_at": record.created_at,
                    "last_result": record.last_result,
                    "workspace": describe_session_workspace(user_id, record.session_id, explicit_cwd=record.cwd),
                    "latest_run": None
                    if latest_run is None
                    else {
                        "run_id": latest_run.run_id,
                        "status": latest_run.status,
                    },
                }
            )
        return {"status": "success", "subagents": subagents}

    async def get_subagent_history(
        self,
        req: TeamBotSubagentHistoryRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        record = self._resolve_subagent_ref(req.user_id, req.agent_ref)
        if record is None:
            raise HTTPException(status_code=404, detail=f"未找到子 Agent: {req.agent_ref}")

        thread_id = f"{req.user_id}#{record.session_id}"
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await self.agent.agent_app.aget_state(config)
        messages = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
        limit = max(1, min(req.limit, 50))
        result = []
        for msg in messages[-limit:]:
            msg_type = type(msg).__name__
            if msg_type == "HumanMessage":
                result.append({"role": "user", "content": msg.content})
            elif msg_type == "AIMessage":
                content = self.extract_text(msg.content)
                entry = {"role": "assistant", "content": content}
                if getattr(msg, "tool_calls", None):
                    entry["tool_calls"] = [
                        {
                            "name": tool_call.get("name", ""),
                            "args": tool_call.get("args", {}),
                        }
                        for tool_call in msg.tool_calls
                    ]
                result.append(entry)
            elif msg_type == "ToolMessage":
                result.append(
                    {
                        "role": "tool",
                        "content": self.extract_text(msg.content),
                        "tool_name": getattr(msg, "name", ""),
                    }
                )

        return {
            "status": "success",
            "subagent": {
                "agent_id": record.agent_id,
                "name": record.name,
                "session_id": record.session_id,
                "agent_type": record.agent_type,
                "description": record.description,
                "parent_session": record.parent_session,
                "status": self._runtime_status_for(req.user_id, record),
                "stored_status": record.status,
                "updated_at": record.updated_at,
                "last_result": record.last_result,
                "workspace": describe_session_workspace(req.user_id, record.session_id, explicit_cwd=record.cwd),
            },
            "messages": result,
        }

    async def cancel_subagent(
        self,
        req: TeamBotSubagentRefRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        record = self._resolve_subagent_ref(req.user_id, req.agent_ref)
        if record is None:
            raise HTTPException(status_code=404, detail=f"未找到子 Agent: {req.agent_ref}")

        task_key = f"{req.user_id}#{record.session_id}"
        cancelled = await self.agent.cancel_task(task_key)
        if cancelled or record.status not in {"completed", "failed", "cancelled"}:
            record = update_subagent_status(
                record.agent_id,
                req.user_id,
                status="cancelled",
                last_result="子 Agent 已通过运行时控制面板取消。",
            ) or record
            latest_run = get_latest_run_for_agent(req.user_id, record.agent_id)
            if latest_run is not None:
                update_run_status(
                    latest_run.run_id,
                    req.user_id,
                    status="cancelled",
                    last_result="子 Agent 已通过运行时控制面板取消。",
                    last_error="cancelled",
                )

        return {
            "status": "success",
            "cancelled": cancelled,
            "subagent": {
                "agent_id": record.agent_id,
                "name": record.name,
                "session_id": record.session_id,
                "agent_type": record.agent_type,
                "status": self._runtime_status_for(req.user_id, record),
                "stored_status": record.status,
                "updated_at": record.updated_at,
                "last_result": record.last_result,
            },
        }

    async def get_tool_policy(self, user_id: str, password: str, x_internal_token: str | None):
        self.verify_auth_or_token(user_id, password, x_internal_token)
        policy = get_tool_policy(user_id)
        return {"status": "success", "policy": serialize_tool_policy(policy)}

    async def update_tool_policy(
        self,
        req: TeamBotToolPolicyUpdateRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        path = save_tool_policy_config(req.user_id, req.policy or {})
        policy = get_tool_policy(req.user_id)
        return {
            "status": "success",
            "definition_path": str(path),
            "policy": serialize_tool_policy(policy),
        }

    async def get_session_runtime(
        self,
        user_id: str,
        session_id: str,
        password: str,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(user_id, password, x_internal_token)
        return {
            "status": "success",
            "session_id": session_id,
            "workspace": describe_session_workspace(user_id, session_id),
            "plan": get_session_plan(user_id, session_id),
            "todos": get_session_todos(user_id, session_id),
            "verifications": list_verification_records(user_id, session_id, limit=20),
            "approvals": [
                {
                    "approval_id": approval.approval_id,
                    "tool_name": approval.tool_name,
                    "status": approval.status,
                    "request_reason": approval.request_reason,
                    "created_at": approval.created_at,
                }
                for approval in list_tool_approvals(user_id, session_id, limit=20)
            ],
        }

    async def update_session_plan(
        self,
        req: TeamBotPlanUpdateRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        save_session_plan(
            req.user_id,
            req.session_id,
            title=req.title,
            status=req.status,
            items=req.items,
        )
        return {
            "status": "success",
            "session_id": req.session_id,
            "plan": get_session_plan(req.user_id, req.session_id),
        }

    async def clear_session_plan(
        self,
        req: TeamBotSessionRuntimeRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        deleted = delete_session_plan(req.user_id, req.session_id)
        return {"status": "success", "deleted": deleted}

    async def update_session_todos(
        self,
        req: TeamBotTodoUpdateRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        save_session_todos(req.user_id, req.session_id, items=req.items)
        return {
            "status": "success",
            "session_id": req.session_id,
            "todos": get_session_todos(req.user_id, req.session_id),
        }

    async def clear_session_todos(
        self,
        req: TeamBotSessionRuntimeRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        deleted = delete_session_todos(req.user_id, req.session_id)
        return {"status": "success", "deleted": deleted}

    async def record_verification(
        self,
        req: TeamBotVerificationCreateRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        verification_id = f"verify-{req.session_id}-{len(list_verification_records(req.user_id, req.session_id, limit=1000)) + 1}"
        add_verification_record(
            req.user_id,
            req.session_id,
            verification_id=verification_id,
            title=req.title,
            status=req.status,
            details=req.details,
        )
        return {
            "status": "success",
            "verification_id": verification_id,
            "verifications": list_verification_records(req.user_id, req.session_id, limit=20),
        }

    async def resolve_tool_approval(
        self,
        req: TeamBotApprovalResolutionRequest,
        x_internal_token: str | None,
    ):
        self.verify_auth_or_token(req.user_id, req.password, x_internal_token)
        normalized_action = "approved" if req.action.lower() in {"approve", "approved", "allow"} else "denied"
        approval = resolve_permission_request(
            user_id=req.user_id,
            approval_id=req.approval_id,
            action=normalized_action,
            reason=req.reason,
            remember=req.remember,
        )
        if approval is None:
            raise HTTPException(status_code=404, detail=f"未找到 tool approval: {req.approval_id}")
        return {
            "status": "success",
            "approval": {
                "approval_id": approval.approval_id,
                "tool_name": approval.tool_name,
                "status": approval.status,
                "remember": req.remember,
            },
        }
