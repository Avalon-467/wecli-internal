from typing import Optional

from pydantic import BaseModel, Field


class Attachment(BaseModel):
    """群聊消息附件（图片/音频/文件）"""
    type: str          # "image" | "audio" | "file"
    name: str          # 文件名，如 "photo.png"
    data: str          # base64 编码内容（不含 data:...;base64, 前缀）
    mime_type: str     # "image/png", "application/pdf", "audio/mp3" 等


class GroupCreateRequest(BaseModel):
    name: str
    team_name: str  # 关联的 team 名称，群成员从 team 配置自动加载
    custom_name: Optional[str] = None  # 自定义群聊标识，group_id = {team_name}_{custom_name}


class GroupUpdateRequest(BaseModel):
    name: Optional[str] = None


class GroupMessageRequest(BaseModel):
    content: str
    sender: Optional[str] = None       # 人类发消息时可省略（自动取 owner）
    sender_session: Optional[str] = ""
    mentions: Optional[list[str]] = None  # 被 @ 的 agent session key 列表 (格式: "user_id#session_id")
    attachments: Optional[list[Attachment]] = None  # 附件列表（图片/音频/文件）


class GroupAddMemberRequest(BaseModel):
    session_id: str                     # 要添加的 agent session ID
    member_type: str = "oasis"          # "oasis" (内部) 或 "ext" (外部)
