"""
TeamBot runtime routes for subagent inspection and policy management.
"""

from typing import Any, Callable

from fastapi import APIRouter, Header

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
from teambot_service import TeamBotService


def create_teambot_router(
    *,
    agent: Any,
    verify_auth_or_token: Callable[[str, str, str | None], None],
    extract_text: Callable[[Any], str],
) -> APIRouter:
    router = APIRouter()
    service = TeamBotService(
        agent=agent,
        verify_auth_or_token=verify_auth_or_token,
        extract_text=extract_text,
    )

    @router.get("/teambot/subagents")
    async def list_subagents(
        user_id: str,
        password: str = "",
        x_internal_token: str | None = Header(None),
    ):
        return await service.list_subagents(user_id, password, x_internal_token)

    @router.post("/teambot/subagents/history")
    async def get_subagent_history(
        req: TeamBotSubagentHistoryRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.get_subagent_history(req, x_internal_token)

    @router.post("/teambot/subagents/cancel")
    async def cancel_subagent(
        req: TeamBotSubagentRefRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.cancel_subagent(req, x_internal_token)

    @router.get("/teambot/tool-policy")
    async def get_tool_policy(
        user_id: str,
        password: str = "",
        x_internal_token: str | None = Header(None),
    ):
        return await service.get_tool_policy(user_id, password, x_internal_token)

    @router.post("/teambot/tool-policy")
    async def update_tool_policy(
        req: TeamBotToolPolicyUpdateRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.update_tool_policy(req, x_internal_token)

    @router.get("/teambot/session-runtime")
    async def get_session_runtime(
        user_id: str,
        session_id: str,
        password: str = "",
        x_internal_token: str | None = Header(None),
    ):
        return await service.get_session_runtime(user_id, session_id, password, x_internal_token)

    @router.post("/teambot/session-plan")
    async def update_session_plan(
        req: TeamBotPlanUpdateRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.update_session_plan(req, x_internal_token)

    @router.delete("/teambot/session-plan")
    async def clear_session_plan(
        req: TeamBotSessionRuntimeRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.clear_session_plan(req, x_internal_token)

    @router.post("/teambot/session-todos")
    async def update_session_todos(
        req: TeamBotTodoUpdateRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.update_session_todos(req, x_internal_token)

    @router.delete("/teambot/session-todos")
    async def clear_session_todos(
        req: TeamBotSessionRuntimeRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.clear_session_todos(req, x_internal_token)

    @router.post("/teambot/verifications")
    async def record_verification(
        req: TeamBotVerificationCreateRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.record_verification(req, x_internal_token)

    @router.post("/teambot/tool-approvals/resolve")
    async def resolve_tool_approval(
        req: TeamBotApprovalResolutionRequest,
        x_internal_token: str | None = Header(None),
    ):
        return await service.resolve_tool_approval(req, x_internal_token)

    return router
