import asyncio
import base64
import json
import os
import secrets
import shutil
import time
from typing import Any, Callable, Literal

import httpx
from fastapi import HTTPException

from auth_utils import extract_user_password_session, is_internal_bearer, parse_bearer_parts
from checkpoint_repository import list_thread_ids_by_prefix
from group_repository import (
    add_group_member,
    clear_group_members,
    create_group_with_members,
    delete_group as delete_group_records,
    get_group,
    get_group_owner,
    get_group_team_name,
    group_exists,
    init_group_db as init_group_db_repo,
    insert_group_message,
    list_group_member_targets,
    list_group_members,
    list_group_messages_after,
    list_groups_for_user,
    list_recent_group_messages,
    remove_group_member,
    update_group_name,
)
from group_models import Attachment, GroupCreateRequest, GroupAddMemberRequest, GroupMessageRequest, GroupUpdateRequest
from logging_utils import get_logger
from session_summary import first_human_title

logger = get_logger("group_service")

# ACP long-lived connection support
try:
    from acp import PROTOCOL_VERSION, Client, connect_to_agent, text_block, image_block, audio_block
    from acp.schema import ClientCapabilities, Implementation, AgentMessageChunk
    _ACP_AVAILABLE = True
except ImportError:
    _ACP_AVAILABLE = False

# Project root for team-scoped paths
_PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))

# ── Text MIME helpers (shared with system_service) ──
_TEXT_MIME_PREFIXES = ("text/",)
_TEXT_MIME_EXACT = {
    "application/json", "application/xml", "application/javascript",
    "application/typescript", "application/x-yaml", "application/yaml",
    "application/toml", "application/x-toml",
    "application/sql", "application/graphql",
    "application/x-sh", "application/x-python",
    "application/csv", "application/x-csv",
    "application/ld+json", "application/manifest+json",
}


def _is_text_mime(mime_type: str) -> bool:
    """判断 MIME 类型是否为文本类。"""
    mime = mime_type.lower().strip()
    if any(mime.startswith(p) for p in _TEXT_MIME_PREFIXES):
        return True
    if mime in _TEXT_MIME_EXACT:
        return True
    if mime.endswith("+json") or mime.endswith("+xml"):
        return True
    return False


def _decode_att_text(att_data: str, max_chars: int = 50000) -> str | None:
    """尝试将附件 base64 数据解码为 UTF-8 文本。失败返回 None。"""
    try:
        raw = base64.b64decode(att_data)
        text = raw.decode("utf-8")
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n\n... (文件过长，已截断，共 {len(raw)} 字节)"
        return text
    except Exception:
        return None


def _load_team_internal_agents(user_id: str, team: str) -> list[dict]:
    """Load internal agents from team's internal_agents.json.

    Returns list of {"user_id": user_id, "session_id": sid, "member_type": "oasis", "name": ...}
    """
    if not user_id or not team:
        return []
    path = os.path.join(_PROJECT_ROOT, "data", "user_files", user_id, "teams", team, "internal_agents.json")
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        result = []
        for a in data:
            if not isinstance(a, dict) or "session" not in a:
                continue
            result.append({
                "user_id": user_id,
                "session_id": a.get("session", ""),
                "member_type": "oasis",
                "name": a.get("name", ""),
                "tag": a.get("tag", ""),
            })
        return result
    except Exception:
        return []


def _load_team_external_agents(user_id: str, team: str) -> list[dict]:
    """Load external agents from team's external_agents.json.

    Returns list of {"user_id": "ext", "session_id": name, "member_type": "ext", "global_name": ...}
    """
    if not user_id or not team:
        return []
    path = os.path.join(_PROJECT_ROOT, "data", "user_files", user_id, "teams", team, "external_agents.json")
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        result = []
        for a in data:
            if not isinstance(a, dict) or "name" not in a:
                continue
            # Support both "config" and "meta" field names for external agent config
            ext_config = a.get("config") or a.get("meta") or {}
            result.append({
                "user_id": "ext",
                "session_id": a.get("name", ""),
                "member_type": "ext",
                "name": a.get("name", ""),
                "tag": a.get("tag", ""),
                "global_name": a.get("global_name", ""),
                "api_url": ext_config.get("api_url", ""),
                "api_key": ext_config.get("api_key", ""),
                "model": ext_config.get("model", ""),
            })
        return result
    except Exception:
        return []


def _load_team_members(user_id: str, team: str) -> list[dict]:
    """Load all team members (internal + external agents).

    Returns list of member dicts with user_id, session_id, member_type, etc.
    """
    internal = _load_team_internal_agents(user_id, team)
    external = _load_team_external_agents(user_id, team)
    return internal + external


async def init_group_db(group_db_path: str) -> None:
    """初始化群聊数据库表结构。"""
    await init_group_db_repo(group_db_path)


# ACP connection cache: key = (user_id, team, agent_name), value = ACP connection info
_acp_connections: dict[tuple, dict] = {}


if _ACP_AVAILABLE:
    class _SecureStreamReader(asyncio.StreamReader):
        """Wraps subprocess stdout, only passing JSON-RPC lines."""
        def __init__(self, real_reader, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._real_reader = real_reader

        async def readline(self):
            while True:
                line = await self._real_reader.readline()
                if not line:
                    return b""
                if line.strip().startswith(b'{'):
                    return line
                continue

    class _ACPClient(Client):
        """ACP protocol callback handler — collects streaming text chunks."""
        def __init__(self):
            self.chunks: list[str] = []

        async def session_update(self, session_id, update, **kwargs):
            if isinstance(update, AgentMessageChunk) and hasattr(update.content, 'text'):
                self.chunks.append(update.content.text)

        def get_and_clear_text(self) -> str:
            text = "".join(self.chunks)
            self.chunks = []
            return text


class GroupService:
    def __init__(
        self,
        *,
        internal_token: str,
        verify_password: Callable[[str, str], bool],
        checkpoint_db_path: str,
        group_db_path: str,
        agent: Any,
    ):
        self.internal_token = internal_token
        self.verify_password = verify_password
        self.checkpoint_db_path = checkpoint_db_path
        self.group_db_path = group_db_path
        self.agent = agent
        self.group_muted: set[str] = set()

    def parse_group_auth(self, authorization: str | None):
        """从 Bearer token 解析用户认证，返回 (user_id, password, session_id)。"""
        parts = parse_bearer_parts(authorization)
        if not parts:
            raise HTTPException(status_code=401, detail="Missing Authorization header")
        if len(parts) < 2:
            raise HTTPException(status_code=401, detail="Invalid token format")

        if is_internal_bearer(parts, self.internal_token):
            uid = parts[1] if len(parts) >= 2 and parts[1] else "system"
            sid = parts[2] if len(parts) > 2 else "default"
            return uid, "", sid

        parsed = extract_user_password_session(parts, default_session="default")
        if not parsed:
            raise HTTPException(status_code=401, detail="Invalid token format")
        uid, pw, sid = parsed
        if not self.verify_password(uid, pw):
            raise HTTPException(status_code=401, detail="认证失败")
        return uid, pw, sid

    async def get_agent_title(self, user_id: str, session_id: str) -> str:
        """从 checkpoint 提取 agent 的 session title（第一条非系统触发 HumanMessage 前50字）。"""
        tid = f"{user_id}#{session_id}"
        try:
            config = {"configurable": {"thread_id": tid}}
            snapshot = await self.agent.agent_app.aget_state(config)
            msgs = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
            title = first_human_title(
                msgs,
                skip_prefixes=("[系统触发]", "[外部学术会议邀请]", "[群聊"),
                title_len=50,
                list_fallback="",
                default=session_id,
            )
            return title
        except Exception:
            pass
        return session_id

    async def _send_to_acp_agent(
        self,
        agent_info: dict,
        message: str,
        attachments: list[Attachment] | None = None,
    ) -> str | None:
        """Send message to external agent via ACP protocol.

        Args:
            agent_info: {"global_name", "tag", "api_url", "api_key", "model", ...}
            message: The message to send (already contains teamclaw_type instruction in prompt)
            attachments: Optional list of Attachment objects (images/audio/files)

        Returns:
            Agent response text, or None if failed.
        """
        if not _ACP_AVAILABLE:
            logger.warning("ACP not available, falling back to HTTP for %s", agent_info.get("name"))
            return await self._send_to_http_agent(agent_info, message, attachments=attachments)

        tag = agent_info.get("tag", "").lower()
        global_name = agent_info.get("global_name", "")
        if not global_name:
            logger.warning("No global_name for external agent %s", agent_info.get("name"))
            return None

        # Determine ACP tool binary from tag
        acp_tool = tag if tag in {"openclaw", "codex"} else "openclaw"
        acp_bin = shutil.which(acp_tool)
        if not acp_bin:
            logger.warning("ACP binary '%s' not found, falling back to HTTP", acp_tool)
            return await self._send_to_http_agent(agent_info, message, attachments=attachments)

        # Build ACP session arg
        acp_session = f"agent:{global_name}:group_chat"

        try:
            cmd = [acp_bin, "acp", "--session", acp_session, "--no-prefix-cwd"]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            safe_stdout = _SecureStreamReader(proc.stdout)
            client = _ACPClient()
            conn = connect_to_agent(client, proc.stdin, safe_stdout)

            # ACP handshake
            await conn.initialize(
                protocol_version=PROTOCOL_VERSION,
                client_capabilities=ClientCapabilities(),
                client_info=Implementation(name="teamclaw-group", version="1.0"),
            )

            session = await conn.new_session(mcp_servers=[], cwd=os.getcwd())

            # Build prompt blocks: text + optional multimodal attachments
            prompt_blocks = [text_block(message)]
            if attachments:
                for att in attachments:
                    if att.type == "image":
                        prompt_blocks.append(image_block(att.data, att.mime_type))
                    elif att.type == "audio":
                        prompt_blocks.append(audio_block(att.data, att.mime_type))
                    else:
                        # file type: try to decode text content, fallback to description
                        if _is_text_mime(att.mime_type):
                            decoded = _decode_att_text(att.data)
                            if decoded is not None:
                                prompt_blocks.append(text_block(
                                    f"\n📄 附件「{att.name}」内容:\n```\n{decoded}\n```"
                                ))
                            else:
                                prompt_blocks.append(text_block(f"[附件: {att.name} ({att.mime_type}), 解码失败]"))
                        else:
                            prompt_blocks.append(text_block(f"[附件: {att.name} ({att.mime_type}), 二进制文件无法展示]"))

            await conn.prompt(
                session_id=session.session_id,
                prompt=prompt_blocks,
            )

            reply = client.get_and_clear_text()

            # Cleanup
            proc.stdout.feed_eof()
            if proc.stdin:
                proc.stdin.close()
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

            return reply if reply else None

        except Exception as e:
            logger.warning("ACP send failed for %s: %s", global_name, e)
            return await self._send_to_http_agent(agent_info, message, attachments=attachments)

    async def _send_to_http_agent(
        self,
        agent_info: dict,
        message: str,
        attachments: list[Attachment] | None = None,
    ) -> str | None:
        """Fallback: send message to external agent via HTTP API.
        
        Message already contains teamclaw_type instruction from caller.
        Supports multimodal content via OpenAI image_url / input_audio format.
        """
        api_url = agent_info.get("api_url", "")
        api_key = agent_info.get("api_key", "")
        model = agent_info.get("model", "gpt-3.5-turbo")

        if not api_url:
            logger.warning("No api_url for external agent %s", agent_info.get("name"))
            return None

        # Normalize URL
        api_url = api_url.rstrip("/")
        if not api_url.endswith("/v1/chat/completions"):
            if not api_url.endswith("/v1"):
                api_url += "/v1"
            api_url += "/chat/completions"

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        # Build message content (multimodal if attachments present)
        if attachments:
            content_parts: list[dict] = [{"type": "text", "text": message}]
            for att in attachments:
                if att.type == "image":
                    data_uri = f"data:{att.mime_type};base64,{att.data}"
                    content_parts.append({
                        "type": "image_url",
                        "image_url": {"url": data_uri},
                    })
                elif att.type == "audio":
                    content_parts.append({
                        "type": "input_audio",
                        "input_audio": {
                            "data": att.data,
                            "format": att.mime_type.split("/")[-1],
                        },
                    })
                else:
                    # Generic file: try to decode text content, fallback to description
                    if _is_text_mime(att.mime_type):
                        decoded = _decode_att_text(att.data)
                        if decoded is not None:
                            content_parts.append({
                                "type": "text",
                                "text": f"\n📄 附件「{att.name}」内容:\n```\n{decoded}\n```",
                            })
                        else:
                            content_parts.append({
                                "type": "text",
                                "text": f"[附件: {att.name} ({att.mime_type}), 解码失败]",
                            })
                    else:
                        content_parts.append({
                            "type": "text",
                            "text": f"[附件: {att.name} ({att.mime_type}), 二进制文件无法展示]",
                        })
            msg_content: str | list = content_parts
        else:
            msg_content = message

        body = {
            "model": model,
            "messages": [{"role": "user", "content": msg_content}],
            "stream": False,
        }

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(api_url, json=body, headers=headers)
            if resp.status_code != 200:
                logger.warning("HTTP API error %d for %s: %s", resp.status_code, agent_info.get("name"), resp.text[:200])
                return None
            data = resp.json()
            return data["choices"][0]["message"]["content"]
        except Exception as e:
            logger.warning("HTTP send failed for %s: %s", agent_info.get("name"), e)
            return None

    async def _handle_external_agent_reply(
        self,
        group_id: str,
        agent_info: dict,
        message: str,
        agent_name: str,
        attachments: list[Attachment] | None = None,
    ):
        """Send message to external agent and handle reply.

        ACP response is NOT automatically posted to group.
        Agent should use CLI tool `groups send` to send messages if needed.
        """
        # Send message (no type instruction - agent decides based on prompt)
        reply = await self._send_to_acp_agent(agent_info, message, attachments=attachments)
        if not reply:
            logger.info("External agent %s did not reply", agent_name)
            return

        # Log the reply but don't post to group
        # Agent should use CLI tool to send messages to group
        logger.info("External agent %s replied (not auto-posting to group): %s", agent_name, reply[:200] if reply else "")

    async def broadcast_to_group(
        self,
        group_id: str,
        sender: str,
        content: str,
        exclude_user: str = "",
        exclude_session: str = "",
        mentions: list[str] | None = None,
        team_name: str = "",
        user_id: str = "",
        attachments: list[Attachment] | None = None,
    ):
        """向群内 agent 成员广播消息（异步 fire-and-forget）。"""
        if group_id in self.group_muted:
            logger.info("群 %s 已静音，跳过广播", group_id)
            return
        members = await list_group_member_targets(self.group_db_path, group_id)
        member_count = len(members)

        # Load external agent configs for ACP/HTTP communication
        external_agents_map: dict[str, dict] = {}
        if team_name and user_id:
            external_agents = _load_team_external_agents(user_id, team_name)
            for ea in external_agents:
                external_agents_map[ea["session_id"]] = ea

        for user_id_member, session_id, is_agent, member_type in members:
            if group_id in self.group_muted:
                logger.info("群 %s 广播中途被静音，停止", group_id)
                return
            if not is_agent:
                continue
            if user_id_member == exclude_user and session_id == exclude_session:
                continue

            member_key = f"{user_id_member}#{session_id}"
            if mentions and member_key not in mentions:
                continue

            # Build message - use prompt instructions to guide agent behavior
            agent_identity = f"你是「{session_id}」"
            sender_key = f"ext#{session_id}" if member_type == "ext" else f"{user_id_member}#{session_id}"
            cli_hint = (f"cd {_PROJECT_ROOT} && "
                        f"uv run scripts/cli.py groups send --group-id {group_id} --sender '{sender_key}' --message '你的回复内容'")

            if mentions and member_key in mentions:
                msg_prefix = f"[群聊 {group_id}] {sender} @你 说:\n"
                msg_suffix = (f"\n\n⚠️ 这是专门 @你 的消息，你必须回复！{agent_identity}。\n"
                              "请先 cd 到项目目录，然后使用 CLI 工具发送消息到群里：\n"
                              f"{cli_hint}\n"
                              "注意：不要在 ACP 响应中直接输出群聊内容，系统不会自动发布你的回复。\n"
                              "[end padding]\n[end padding]\n[end padding]")
            else:
                msg_prefix = f"[群聊 {group_id} 成员数:{member_count}] {sender} 说:\n"
                msg_suffix = (f"\n\n{agent_identity}，仅当消息与你直接相关时才回复。\n"
                              "如果需要回复，请先 cd 到项目目录，然后使用 CLI 工具发送消息到群里：\n"
                              f"{cli_hint}\n"
                              "注意：不要在 ACP 响应中直接输出群聊内容，系统不会自动发布你的回复。\n"
                              "[end padding]\n[end padding]\n[end padding]")

            msg_text = msg_prefix + content + msg_suffix

            # Append attachment descriptions to text message
            if attachments:
                attach_desc = "\n".join(
                    f"  📎 {att.name} ({att.type}/{att.mime_type})" for att in attachments
                )
                msg_text = msg_prefix + content + f"\n\n[随消息附件]\n{attach_desc}" + msg_suffix

            # Handle different member types
            if member_type == "ext":
                # External agent: use ACP or HTTP, then handle reply
                agent_info = external_agents_map.get(session_id, {})
                if agent_info:
                    # Create task to send and handle reply (pass attachments for multimodal)
                    asyncio.create_task(
                        self._handle_external_agent_reply(
                            group_id, agent_info, msg_text, session_id,
                            attachments=attachments,
                        )
                    )
                else:
                    logger.warning("External agent %s not found in team config", session_id)
            else:
                # Internal oasis agent: use HTTP trigger
                my_title = await self.get_agent_title(user_id_member, session_id)
                trigger_url = f"http://127.0.0.1:{os.getenv('PORT_AGENT', '51200')}/system_trigger"

                # Build trigger message with prompt instructions (similar to external agent)
                trigger_suffix = ("\n\n如果需要回复，请先 cd 到项目目录，然后使用 CLI 工具发送消息到群里：\n"
                                  f"cd {_PROJECT_ROOT} && uv run scripts/cli.py groups send --group-id {group_id} --sender '{user_id_member}#{session_id}' --message '你的回复内容'\n"
                                  "注意：系统不会自动发布你的回复到群里，必须使用 CLI 工具。\n"
                                  "[end padding]\n[end padding]\n[end padding]")

                # Append attachment descriptions for internal agent trigger
                attach_hint = ""
                if attachments:
                    attach_desc = "\n".join(
                        f"  📎 {att.name} ({att.type}/{att.mime_type})" for att in attachments
                    )
                    attach_hint = f"\n\n[随消息附件]\n{attach_desc}"

                if mentions and member_key in mentions:
                    trigger_msg = (f"[群聊 {group_id} 成员数:{member_count}] {sender} @你 说:\n{content}{attach_hint}\n\n"
                                   f"(⚠️ 这是专门 @你 的消息，你必须回复！"
                                   f"你在群聊中的身份/角色是「{my_title}」，回复时请体现你的专业角色视角。)"
                                   f"{trigger_suffix}")
                else:
                    trigger_msg = (f"[群聊 {group_id} 成员数:{member_count}] {sender} 说:\n{content}{attach_hint}\n\n"
                                   f"(你在群聊中的身份/角色是「{my_title}」，回复时请体现你的专业角色视角。"
                                   f"仅当消息与你直接相关、点名你、向你提问、或面向所有人时，"
                                   f"才需要回复。其他情况请忽略，不要回应。)"
                                   f"{trigger_suffix}")

                try:
                    trigger_body: dict = {
                        "user_id": user_id_member,
                        "session_id": session_id,
                        "text": trigger_msg,
                    }
                    # Pass real attachment data to internal agent (multimodal support)
                    if attachments:
                        trigger_body["attachments"] = [
                            a.model_dump() for a in attachments
                        ]
                    async with httpx.AsyncClient(timeout=30) as client:
                        await client.post(
                            trigger_url,
                            headers={"X-Internal-Token": self.internal_token},
                            json=trigger_body,
                        )
                except Exception as e:
                    logger.warning("广播到 %s#%s 失败: %s", user_id_member, session_id, e)

    async def create_group(self, req: GroupCreateRequest, authorization: str | None):
        uid, _, _ = self.parse_group_auth(authorization)

        # Private chat (custom_name starts with "private_"): create empty group,
        # the caller will add the single target agent via POST /members afterwards.
        # Regular group chat: load all team members from config.
        is_private = req.custom_name and req.custom_name.startswith("private_")
        if is_private:
            members = []
        else:
            members = _load_team_members(uid, req.team_name)

        # group_id 格式: {team_name}_{custom_name} 或直接使用 team_name
        if req.custom_name:
            group_id = f"{req.team_name}_{req.custom_name}"
        else:
            group_id = req.team_name
        if await group_exists(self.group_db_path, group_id):
            raise HTTPException(status_code=409, detail=f"群聊 '{group_id}' 已存在")
        now = time.time()
        await create_group_with_members(
            self.group_db_path,
            group_id=group_id,
            name=req.name,
            owner=uid,
            team_name=req.team_name,
            custom_name=req.custom_name or "",
            created_at=now,
            members=members,
        )
        return {"group_id": group_id, "name": req.name, "owner": uid, "team_name": req.team_name, "custom_name": req.custom_name, "member_count": len(members)}

    async def list_groups(self, authorization: str | None):
        uid, _, _ = self.parse_group_auth(authorization)
        return await list_groups_for_user(self.group_db_path, uid)

    async def get_group(self, group_id: str, authorization: str | None):
        self.parse_group_auth(authorization)
        group = await get_group(self.group_db_path, group_id)
        if not group:
            raise HTTPException(status_code=404, detail="群聊不存在")

        # 从 team 配置加载 agent name 映射，用于显示友好名字（而不是 session title）
        team_name = group.get("team_name", "")
        owner = group.get("owner", "")
        # 构建 session_id -> config name 映射
        agent_name_map: dict[str, str] = {}
        if team_name and owner:
            for ia in _load_team_internal_agents(owner, team_name):
                sid = ia.get("session_id", "")
                name = ia.get("name", "")
                if sid and name:
                    agent_name_map[sid] = name
            for ea in _load_team_external_agents(owner, team_name):
                sid = ea.get("session_id", "")
                name = ea.get("name", "")
                if sid and name:
                    agent_name_map[sid] = name

        members = await list_group_members(self.group_db_path, group_id)
        for member in members:
            if not member.get("is_agent"):
                continue
            sid = member.get("session_id", "")
            # 优先使用 team 配置中的 name 作为显示名
            config_name = agent_name_map.get(sid, "")
            if config_name:
                member["title"] = config_name
            elif member.get("member_type") == "ext":
                member["title"] = sid or "外部Agent"
            else:
                member["title"] = await self.get_agent_title(member["user_id"], sid)

        messages = await list_recent_group_messages(self.group_db_path, group_id, limit=100)
        return {**group, "members": members, "messages": messages}

    async def get_group_messages(self, group_id: str, after_id: int, authorization: str | None):
        self.parse_group_auth(authorization)
        messages = await list_group_messages_after(self.group_db_path, group_id, after_id, limit=200)
        return {"messages": messages}

    async def post_group_message(
        self,
        group_id: str,
        req: GroupMessageRequest,
        authorization: str | None,
        x_internal_token: str | None,
    ):
        sender = ""
        sender_session = req.sender_session or ""

        if x_internal_token and x_internal_token == self.internal_token:
            sender = req.sender or "agent"
            uid = "agent"
        else:
            uid, _, sid = self.parse_group_auth(authorization)
            sender = req.sender or uid
            sender_session = sid

        now = time.time()
        if not await group_exists(self.group_db_path, group_id):
            raise HTTPException(status_code=404, detail="群聊不存在")

        # Get team_name for external agent lookup
        team_name = await get_group_team_name(self.group_db_path, group_id)

        # Resolve real owner user_id for team config loading (fixes internal token path)
        broadcast_uid = uid
        if uid == "agent":
            owner = await get_group_owner(self.group_db_path, group_id)
            broadcast_uid = owner or ""

        # Serialize attachments for DB storage
        attachments_json = "[]"
        if req.attachments:
            attachments_json = json.dumps([a.model_dump() for a in req.attachments])

        msg_id = await insert_group_message(
            self.group_db_path,
            group_id=group_id,
            sender=sender,
            sender_session=sender_session,
            content=req.content,
            attachments=attachments_json,
            timestamp=now,
        )

        exclude_uid = sender.split("#")[0] if "#" in sender else sender
        asyncio.create_task(
            self.broadcast_to_group(
                group_id,
                sender,
                req.content,
                exclude_user=exclude_uid,
                exclude_session=sender_session,
                mentions=req.mentions,
                team_name=team_name or "",
                user_id=broadcast_uid,
                attachments=req.attachments,
            )
        )

        return {"status": "sent", "sender": sender, "timestamp": now, "id": msg_id}

    async def update_group(self, group_id: str, req: GroupUpdateRequest, authorization: str | None):
        uid, _, _ = self.parse_group_auth(authorization)
        owner = await get_group_owner(self.group_db_path, group_id)
        if not owner:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if owner != uid:
            raise HTTPException(status_code=403, detail="只有群主可以修改群设置")

        if req.name:
            await update_group_name(self.group_db_path, group_id, req.name)

        return {"status": "updated"}

    async def delete_group(self, group_id: str, authorization: str | None):
        uid, _, _ = self.parse_group_auth(authorization)
        owner = await get_group_owner(self.group_db_path, group_id)
        if not owner:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if owner != uid:
            raise HTTPException(status_code=403, detail="只有群主可以删除群")
        await delete_group_records(self.group_db_path, group_id)
        return {"status": "deleted"}

    async def sync_group_members(self, group_id: str, authorization: str | None):
        """Sync group members from team configuration.

        This will:
        1. Clear all existing non-owner members
        2. Reload members from team config (internal_agents.json + external_agents.json)
        3. Add the reloaded members to the group
        """
        uid, _, _ = self.parse_group_auth(authorization)
        owner = await get_group_owner(self.group_db_path, group_id)
        if not owner:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if owner != uid:
            raise HTTPException(status_code=403, detail="只有群主可以同步群成员")

        # Get team_name from database (group_id may be "{team_name}_{custom_name}")
        team_name = await get_group_team_name(self.group_db_path, group_id)

        # Load current members from team config
        new_members = _load_team_members(uid, team_name)

        # Clear existing non-owner members
        await clear_group_members(self.group_db_path, group_id=group_id, keep_owners=True)

        # Add new members
        now = time.time()
        added_count = 0
        for m in new_members:
            m_uid = m.get("user_id", "")
            m_sid = m.get("session_id", "default")
            m_type = m.get("member_type", "oasis")
            if m_uid:
                await add_group_member(
                    self.group_db_path,
                    group_id=group_id,
                    user_id=m_uid,
                    session_id=m_sid,
                    member_type=m_type,
                    joined_at=now,
                )
                added_count += 1

        return {
            "status": "synced",
            "group_id": group_id,
            "added_members": added_count,
        }

    async def mute_group(self, group_id: str, authorization: str | None):
        self.parse_group_auth(authorization)
        self.group_muted.add(group_id)
        return {"status": "muted", "group_id": group_id}

    async def unmute_group(self, group_id: str, authorization: str | None):
        self.parse_group_auth(authorization)
        self.group_muted.discard(group_id)
        return {"status": "unmuted", "group_id": group_id}

    async def group_mute_status(self, group_id: str, authorization: str | None):
        self.parse_group_auth(authorization)
        return {"muted": group_id in self.group_muted}

    async def list_available_sessions(self, group_id: str, authorization: str | None):
        uid, _, _ = self.parse_group_auth(authorization)
        prefix = f"{uid}#"
        sessions = []
        try:
            rows = await list_thread_ids_by_prefix(self.checkpoint_db_path, prefix)

            for thread_id in rows:
                sid = thread_id[len(prefix):]
                config = {"configurable": {"thread_id": thread_id}}
                snapshot = await self.agent.agent_app.aget_state(config)
                msgs = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
                first_human = first_human_title(
                    msgs,
                    skip_prefixes=("[系统触发]", "[外部学术会议邀请]"),
                    title_len=80,
                    list_fallback="(图片消息)",
                    default="",
                )

                sessions.append({
                    "session_id": sid,
                    "title": first_human or f"Session {sid}",
                })
        except Exception as e:
            return {"sessions": [], "error": str(e)}

        return {"sessions": sessions}

    async def add_single_member(self, group_id: str, req: GroupAddMemberRequest, authorization: str | None):
        """向群聊中添加单个 agent 成员。"""
        uid, _, _ = self.parse_group_auth(authorization)
        owner = await get_group_owner(self.group_db_path, group_id)
        if not owner:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if owner != uid:
            raise HTTPException(status_code=403, detail="只有群主可以添加成员")

        # 判断 member_type：内部 agent 的 user_id 是群主 uid，外部 agent 的 user_id 是 "ext"
        if req.member_type == "ext":
            m_uid = "ext"
        else:
            m_uid = uid

        await add_group_member(
            self.group_db_path,
            group_id=group_id,
            user_id=m_uid,
            session_id=req.session_id,
            member_type=req.member_type,
            joined_at=time.time(),
        )
        return {"status": "added", "user_id": m_uid, "session_id": req.session_id}

    async def remove_single_member(self, group_id: str, user_id: str, session_id: str, authorization: str | None):
        """从群聊中移除单个 agent 成员。"""
        uid, _, _ = self.parse_group_auth(authorization)
        owner = await get_group_owner(self.group_db_path, group_id)
        if not owner:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if owner != uid:
            raise HTTPException(status_code=403, detail="只有群主可以移除成员")

        await remove_group_member(
            self.group_db_path,
            group_id=group_id,
            user_id=user_id,
            session_id=session_id,
        )
        return {"status": "removed", "user_id": user_id, "session_id": session_id}
