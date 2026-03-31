"""
Persistent runtime primitives for TeamBot.

Provides:
- durable delegated run records
- plan / todo state
- verification records
- manual tool approval queue
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "teambot_runtime.db"


class _ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _future_timestamp(hours: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def get_runtime_db_path(db_path: str | os.PathLike | None = None) -> Path:
    explicit = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    explicit.parent.mkdir(parents=True, exist_ok=True)
    return explicit


def _connect(db_path: str | os.PathLike | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(get_runtime_db_path(db_path), factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teambot_runs (
            run_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            parent_session TEXT NOT NULL DEFAULT '',
            agent_type TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            input_text TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'queued',
            timeout_seconds INTEGER NOT NULL DEFAULT 300,
            max_turns INTEGER,
            wait_mode INTEGER NOT NULL DEFAULT 0,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            last_result TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_teambot_runs_user_updated
        ON teambot_runs(user_id, updated_at DESC)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teambot_session_plans (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            items_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, session_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teambot_verifications (
            verification_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_teambot_verifications_session
        ON teambot_verifications(user_id, session_id, created_at DESC)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teambot_tool_approvals (
            approval_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            args_json TEXT NOT NULL,
            args_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            request_reason TEXT NOT NULL DEFAULT '',
            resolution_reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_teambot_tool_approvals_lookup
        ON teambot_tool_approvals(user_id, session_id, tool_name, args_hash, status, expires_at)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teambot_session_todos (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            items_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, session_id)
        )
        """
    )
    existing_plan_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(teambot_session_plans)").fetchall()
    }
    if "status" not in existing_plan_columns:
        conn.execute(
            "ALTER TABLE teambot_session_plans ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"
        )
    return conn


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _stable_args_hash(tool_name: str, args: dict[str, Any]) -> str:
    normalized = _json_dumps({"tool_name": tool_name, "args": args or {}})
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TeamBotRunRecord:
    run_id: str
    user_id: str
    agent_id: str
    session_id: str
    parent_session: str
    agent_type: str
    title: str
    input_text: str
    status: str
    timeout_seconds: int
    max_turns: int | None
    wait_mode: bool
    attempt_count: int
    last_error: str
    last_result: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ToolApprovalRecord:
    approval_id: str
    user_id: str
    session_id: str
    tool_name: str
    args_json: str
    args_hash: str
    status: str
    request_reason: str
    resolution_reason: str
    created_at: str
    updated_at: str
    expires_at: str


def _row_to_run(row: sqlite3.Row | None) -> TeamBotRunRecord | None:
    if row is None:
        return None
    data = dict(row)
    data["wait_mode"] = bool(data["wait_mode"])
    return TeamBotRunRecord(**data)


def _row_to_approval(row: sqlite3.Row | None) -> ToolApprovalRecord | None:
    if row is None:
        return None
    return ToolApprovalRecord(**dict(row))


def create_run_record(
    *,
    run_id: str,
    user_id: str,
    agent_id: str,
    session_id: str,
    parent_session: str,
    agent_type: str,
    title: str,
    input_text: str,
    status: str,
    timeout_seconds: int,
    max_turns: int | None,
    wait_mode: bool,
) -> TeamBotRunRecord:
    now = utc_now()
    return TeamBotRunRecord(
        run_id=run_id,
        user_id=user_id,
        agent_id=agent_id,
        session_id=session_id,
        parent_session=parent_session,
        agent_type=agent_type,
        title=title,
        input_text=input_text,
        status=status,
        timeout_seconds=timeout_seconds,
        max_turns=max_turns,
        wait_mode=wait_mode,
        attempt_count=0,
        last_error="",
        last_result="",
        created_at=now,
        updated_at=now,
    )


def upsert_run(record: TeamBotRunRecord, db_path: str | os.PathLike | None = None) -> TeamBotRunRecord:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO teambot_runs (
                run_id, user_id, agent_id, session_id, parent_session, agent_type,
                title, input_text, status, timeout_seconds, max_turns, wait_mode,
                attempt_count, last_error, last_result, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status=excluded.status,
                timeout_seconds=excluded.timeout_seconds,
                max_turns=excluded.max_turns,
                attempt_count=excluded.attempt_count,
                last_error=excluded.last_error,
                last_result=excluded.last_result,
                parent_session=excluded.parent_session,
                title=excluded.title,
                input_text=excluded.input_text,
                updated_at=excluded.updated_at
            """,
            (
                record.run_id,
                record.user_id,
                record.agent_id,
                record.session_id,
                record.parent_session,
                record.agent_type,
                record.title,
                record.input_text,
                record.status,
                record.timeout_seconds,
                record.max_turns,
                1 if record.wait_mode else 0,
                record.attempt_count,
                record.last_error,
                record.last_result,
                record.created_at,
                record.updated_at,
            ),
        )
        conn.commit()
    return record


def get_run(run_id: str, user_id: str, db_path: str | os.PathLike | None = None) -> TeamBotRunRecord | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM teambot_runs WHERE run_id = ? AND user_id = ?",
            (run_id, user_id),
        ).fetchone()
    return _row_to_run(row)


def list_runs_for_agent(
    user_id: str,
    agent_id: str,
    db_path: str | os.PathLike | None = None,
    limit: int = 20,
) -> list[TeamBotRunRecord]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM teambot_runs
            WHERE user_id = ? AND agent_id = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (user_id, agent_id, max(1, limit)),
        ).fetchall()
    return [_row_to_run(row) for row in rows if row is not None]


def get_latest_run_for_agent(
    user_id: str,
    agent_id: str,
    db_path: str | os.PathLike | None = None,
) -> TeamBotRunRecord | None:
    records = list_runs_for_agent(user_id, agent_id, db_path=db_path, limit=1)
    return records[0] if records else None


def list_recoverable_runs(db_path: str | os.PathLike | None = None) -> list[TeamBotRunRecord]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM teambot_runs
            WHERE status IN ('queued', 'running')
            ORDER BY updated_at ASC
            """
        ).fetchall()
    return [_row_to_run(row) for row in rows if row is not None]


def update_run_status(
    run_id: str,
    user_id: str,
    *,
    status: str | None = None,
    last_error: str | None = None,
    last_result: str | None = None,
    attempt_delta: int = 0,
    parent_session: str | None = None,
    db_path: str | os.PathLike | None = None,
) -> TeamBotRunRecord | None:
    record = get_run(run_id, user_id, db_path=db_path)
    if record is None:
        return None
    updated = TeamBotRunRecord(
        run_id=record.run_id,
        user_id=record.user_id,
        agent_id=record.agent_id,
        session_id=record.session_id,
        parent_session=parent_session if parent_session is not None else record.parent_session,
        agent_type=record.agent_type,
        title=record.title,
        input_text=record.input_text,
        status=status or record.status,
        timeout_seconds=record.timeout_seconds,
        max_turns=record.max_turns,
        wait_mode=record.wait_mode,
        attempt_count=record.attempt_count + attempt_delta,
        last_error=last_error if last_error is not None else record.last_error,
        last_result=last_result if last_result is not None else record.last_result,
        created_at=record.created_at,
        updated_at=utc_now(),
    )
    return upsert_run(updated, db_path=db_path)


def _normalize_plan_items(items: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        step = str(item.get("step") or "").strip()
        if not step:
            continue
        status = str(item.get("status") or "pending").strip().lower()
        if status not in {"pending", "in_progress", "completed"}:
            status = "pending"
        notes = str(item.get("notes") or "").strip()
        normalized.append({"step": step, "status": status, "notes": notes})
    return normalized


def save_session_plan(
    user_id: str,
    session_id: str,
    *,
    title: str,
    status: str = "active",
    items: list[dict[str, Any]],
    db_path: str | os.PathLike | None = None,
) -> None:
    now = utc_now()
    normalized_items = _normalize_plan_items(items)
    normalized_status = (status or "active").strip().lower()
    if normalized_status not in {"active", "completed", "archived"}:
        normalized_status = "active"
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO teambot_session_plans (
                user_id, session_id, title, status, items_json, updated_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, session_id) DO UPDATE SET
                title=excluded.title,
                status=excluded.status,
                items_json=excluded.items_json,
                updated_at=excluded.updated_at
            """,
            (
                user_id,
                session_id,
                title.strip(),
                normalized_status,
                _json_dumps(normalized_items),
                now,
                now,
            ),
        )
        conn.commit()


def get_session_plan(
    user_id: str,
    session_id: str,
    db_path: str | os.PathLike | None = None,
) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT title, status, items_json, updated_at, created_at
            FROM teambot_session_plans
            WHERE user_id = ? AND session_id = ?
            """,
            (user_id, session_id),
        ).fetchone()
    if row is None:
        return None
    try:
        items = json.loads(row["items_json"] or "[]")
    except json.JSONDecodeError:
        items = []
    return {
        "title": row["title"],
        "status": row["status"],
        "items": _normalize_plan_items(items),
        "updated_at": row["updated_at"],
        "created_at": row["created_at"],
    }


def delete_session_plan(
    user_id: str,
    session_id: str,
    db_path: str | os.PathLike | None = None,
) -> int:
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            DELETE FROM teambot_session_plans
            WHERE user_id = ? AND session_id = ?
            """,
            (user_id, session_id),
        )
        conn.commit()
        return cursor.rowcount


def save_session_todos(
    user_id: str,
    session_id: str,
    *,
    items: list[dict[str, Any]],
    db_path: str | os.PathLike | None = None,
) -> None:
    now = utc_now()
    normalized_items = _normalize_plan_items(items)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO teambot_session_todos (
                user_id, session_id, items_json, updated_at, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, session_id) DO UPDATE SET
                items_json=excluded.items_json,
                updated_at=excluded.updated_at
            """,
            (
                user_id,
                session_id,
                _json_dumps(normalized_items),
                now,
                now,
            ),
        )
        conn.commit()


def get_session_todos(
    user_id: str,
    session_id: str,
    db_path: str | os.PathLike | None = None,
) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT items_json, updated_at, created_at
            FROM teambot_session_todos
            WHERE user_id = ? AND session_id = ?
            """,
            (user_id, session_id),
        ).fetchone()
    if row is None:
        return None
    try:
        items = json.loads(row["items_json"] or "[]")
    except json.JSONDecodeError:
        items = []
    return {
        "items": _normalize_plan_items(items),
        "updated_at": row["updated_at"],
        "created_at": row["created_at"],
    }


def delete_session_todos(
    user_id: str,
    session_id: str,
    db_path: str | os.PathLike | None = None,
) -> int:
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            DELETE FROM teambot_session_todos
            WHERE user_id = ? AND session_id = ?
            """,
            (user_id, session_id),
        )
        conn.commit()
        return cursor.rowcount


def add_verification_record(
    user_id: str,
    session_id: str,
    *,
    verification_id: str,
    title: str,
    status: str,
    details: str,
    db_path: str | os.PathLike | None = None,
) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO teambot_verifications (
                verification_id, user_id, session_id, title, status, details, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                verification_id,
                user_id,
                session_id,
                title.strip(),
                status.strip().lower(),
                details,
                utc_now(),
            ),
        )
        conn.commit()


def list_verification_records(
    user_id: str,
    session_id: str,
    *,
    limit: int = 20,
    db_path: str | os.PathLike | None = None,
) -> list[dict[str, str]]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT verification_id, title, status, details, created_at
            FROM teambot_verifications
            WHERE user_id = ? AND session_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, session_id, max(1, limit)),
        ).fetchall()
    return [dict(row) for row in rows]


def create_tool_approval_request(
    user_id: str,
    session_id: str,
    *,
    approval_id: str,
    tool_name: str,
    args: dict[str, Any],
    request_reason: str,
    db_path: str | os.PathLike | None = None,
    expiry_hours: int = 12,
) -> ToolApprovalRecord:
    now = utc_now()
    args_json = _json_dumps(args or {})
    args_hash = _stable_args_hash(tool_name, args or {})
    record = ToolApprovalRecord(
        approval_id=approval_id,
        user_id=user_id,
        session_id=session_id,
        tool_name=tool_name,
        args_json=args_json,
        args_hash=args_hash,
        status="pending",
        request_reason=request_reason,
        resolution_reason="",
        created_at=now,
        updated_at=now,
        expires_at=_future_timestamp(expiry_hours),
    )
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO teambot_tool_approvals (
                approval_id, user_id, session_id, tool_name, args_json, args_hash,
                status, request_reason, resolution_reason, created_at, updated_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.approval_id,
                record.user_id,
                record.session_id,
                record.tool_name,
                record.args_json,
                record.args_hash,
                record.status,
                record.request_reason,
                record.resolution_reason,
                record.created_at,
                record.updated_at,
                record.expires_at,
            ),
        )
        conn.commit()
    return record


def list_tool_approvals(
    user_id: str,
    session_id: str | None = None,
    *,
    status: str | None = None,
    db_path: str | os.PathLike | None = None,
    limit: int = 50,
) -> list[ToolApprovalRecord]:
    query = [
        "SELECT * FROM teambot_tool_approvals WHERE user_id = ?",
    ]
    params: list[Any] = [user_id]
    if session_id:
        query.append("AND session_id = ?")
        params.append(session_id)
    if status:
        query.append("AND status = ?")
        params.append(status)
    query.append("ORDER BY updated_at DESC LIMIT ?")
    params.append(max(1, limit))
    with _connect(db_path) as conn:
        rows = conn.execute(" ".join(query), params).fetchall()
    return [_row_to_approval(row) for row in rows if row is not None]


def find_active_approval_for_action(
    user_id: str,
    session_id: str,
    tool_name: str,
    args: dict[str, Any],
    db_path: str | os.PathLike | None = None,
) -> ToolApprovalRecord | None:
    args_hash = _stable_args_hash(tool_name, args or {})
    now = utc_now()
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM teambot_tool_approvals
            WHERE user_id = ?
              AND session_id = ?
              AND tool_name = ?
              AND args_hash = ?
              AND status IN ('approved', 'used')
              AND expires_at >= ?
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (user_id, session_id, tool_name, args_hash, now),
        ).fetchone()
    return _row_to_approval(row)


def find_pending_approval_for_action(
    user_id: str,
    session_id: str,
    tool_name: str,
    args: dict[str, Any],
    db_path: str | os.PathLike | None = None,
) -> ToolApprovalRecord | None:
    args_hash = _stable_args_hash(tool_name, args or {})
    now = utc_now()
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM teambot_tool_approvals
            WHERE user_id = ?
              AND session_id = ?
              AND tool_name = ?
              AND args_hash = ?
              AND status = 'pending'
              AND expires_at >= ?
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (user_id, session_id, tool_name, args_hash, now),
        ).fetchone()
    return _row_to_approval(row)


def update_tool_approval_status(
    approval_id: str,
    user_id: str,
    *,
    status: str,
    resolution_reason: str = "",
    db_path: str | os.PathLike | None = None,
) -> ToolApprovalRecord | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM teambot_tool_approvals
            WHERE approval_id = ? AND user_id = ?
            """,
            (approval_id, user_id),
        ).fetchone()
        if row is None:
            return None
        updated_at = utc_now()
        conn.execute(
            """
            UPDATE teambot_tool_approvals
            SET status = ?, resolution_reason = ?, updated_at = ?
            WHERE approval_id = ? AND user_id = ?
            """,
            (status, resolution_reason, updated_at, approval_id, user_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM teambot_tool_approvals WHERE approval_id = ? AND user_id = ?",
            (approval_id, user_id),
        ).fetchone()
    return _row_to_approval(row)
