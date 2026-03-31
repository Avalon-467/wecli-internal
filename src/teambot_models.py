"""
Pydantic request models for TeamBot runtime APIs.
"""

from pydantic import BaseModel, Field


class TeamBotSubagentRefRequest(BaseModel):
    user_id: str
    password: str = ""
    agent_ref: str


class TeamBotSubagentHistoryRequest(TeamBotSubagentRefRequest):
    limit: int = 12


class TeamBotToolPolicyUpdateRequest(BaseModel):
    user_id: str
    password: str = ""
    policy: dict


class TeamBotSessionRuntimeRequest(BaseModel):
    user_id: str
    password: str = ""
    session_id: str


class TeamBotPlanUpdateRequest(TeamBotSessionRuntimeRequest):
    title: str
    status: str = "active"
    items: list[dict] = Field(default_factory=list)


class TeamBotTodoUpdateRequest(TeamBotSessionRuntimeRequest):
    items: list[dict] = Field(default_factory=list)


class TeamBotVerificationCreateRequest(TeamBotSessionRuntimeRequest):
    title: str
    status: str = "passed"
    details: str = ""


class TeamBotApprovalResolutionRequest(BaseModel):
    user_id: str
    password: str = ""
    approval_id: str
    action: str = "approve"
    reason: str = ""
    remember: bool = False
    session_id: str = ""
