import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

if "fastapi" not in sys.modules:
    fastapi_stub = types.ModuleType("fastapi")

    class HTTPException(Exception):
        def __init__(self, status_code=None, detail=None):
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    fastapi_stub.HTTPException = HTTPException
    sys.modules["fastapi"] = fastapi_stub

from teambot_models import TeamBotSubagentHistoryRequest, TeamBotSubagentRefRequest
from teambot_models import (
    TeamBotApprovalResolutionRequest,
    TeamBotPlanUpdateRequest,
    TeamBotSessionRuntimeRequest,
    TeamBotTodoUpdateRequest,
    TeamBotVerificationCreateRequest,
)
import teambot_policy
import teambot_runtime_store as runtime_store
from teambot_service import TeamBotService
from teambot_subagents import create_subagent_record, upsert_subagent


class HumanMessage:
    def __init__(self, content):
        self.content = content


class AIMessage:
    def __init__(self, content, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []


class ToolMessage:
    def __init__(self, content, name=""):
        self.content = content
        self.name = name


class _FakeAgentApp:
    def __init__(self, snapshots):
        self._snapshots = snapshots

    async def aget_state(self, config):
        thread_id = config["configurable"]["thread_id"]
        return types.SimpleNamespace(values={"messages": self._snapshots.get(thread_id, [])})


class _FakeAgent:
    def __init__(self, snapshots, active_keys=None, statuses=None):
        self.agent_app = _FakeAgentApp(snapshots)
        self._active_keys = set(active_keys or [])
        self._statuses = statuses or {}
        self.cancelled = []

    def list_active_task_keys(self, prefix=""):
        return [key for key in self._active_keys if key.startswith(prefix)]

    def get_all_thread_status(self, prefix):
        return {
            key: value
            for key, value in self._statuses.items()
            if key.startswith(prefix)
        }

    async def cancel_task(self, task_key):
        self.cancelled.append(task_key)
        self._active_keys.discard(task_key)
        return True


class TeamBotServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_history_and_cancel_subagent(self):
        with TemporaryDirectory() as tmpdir:
            import teambot_subagents as store
            original_db_path = store.DEFAULT_DB_PATH
            original_runtime_db_path = runtime_store.DEFAULT_DB_PATH
            store.DEFAULT_DB_PATH = Path(tmpdir) / "subagents.db"
            runtime_store.DEFAULT_DB_PATH = Path(tmpdir) / "runtime.db"
            try:
                record = create_subagent_record(
                    agent_id="worker1",
                    user_id="alice",
                    session_id="subagent__research__worker1",
                    agent_type="research",
                    name="worker-1",
                    description="Investigate runtime",
                    parent_session="default",
                    status="running",
                )
                upsert_subagent(record)

                snapshots = {
                    "alice#subagent__research__worker1": [
                        HumanMessage("Inspect runtime"),
                        AIMessage("Done", tool_calls=[{"name": "read_file", "args": {"filename": "README.md"}}]),
                        ToolMessage("README content", name="read_file"),
                    ]
                }
                agent = _FakeAgent(
                    snapshots,
                    active_keys={"alice#subagent__research__worker1"},
                    statuses={"alice#subagent__research__worker1": {"busy": True}},
                )
                service = TeamBotService(
                    agent=agent,
                    verify_auth_or_token=lambda user_id, password, token: None,
                    extract_text=lambda content: content if isinstance(content, str) else str(content),
                )

                listed = await service.list_subagents("alice", "", None)
                self.assertEqual(listed["status"], "success")
                self.assertEqual(listed["subagents"][0]["status"], "running")

                history = await service.get_subagent_history(
                    TeamBotSubagentHistoryRequest(user_id="alice", agent_ref="worker1", limit=5),
                    None,
                )
                self.assertEqual(history["status"], "success")
                self.assertEqual(len(history["messages"]), 3)
                self.assertEqual(history["messages"][1]["tool_calls"][0]["name"], "read_file")

                cancelled = await service.cancel_subagent(
                    TeamBotSubagentRefRequest(user_id="alice", agent_ref="worker1"),
                    None,
                )
                self.assertEqual(cancelled["status"], "success")
                self.assertEqual(cancelled["subagent"]["stored_status"], "cancelled")
                self.assertEqual(agent.cancelled, ["alice#subagent__research__worker1"])
            finally:
                store.DEFAULT_DB_PATH = original_db_path
                runtime_store.DEFAULT_DB_PATH = original_runtime_db_path

    async def test_session_runtime_and_approval_resolution(self):
        with TemporaryDirectory() as tmpdir:
            import teambot_subagents as store
            original_db_path = store.DEFAULT_DB_PATH
            original_runtime_db_path = runtime_store.DEFAULT_DB_PATH
            original_policy_root = teambot_policy.PROJECT_ROOT
            store.DEFAULT_DB_PATH = Path(tmpdir) / "subagents.db"
            runtime_store.DEFAULT_DB_PATH = Path(tmpdir) / "runtime.db"
            teambot_policy.PROJECT_ROOT = Path(tmpdir)
            try:
                service = TeamBotService(
                    agent=_FakeAgent({}, active_keys=set(), statuses={}),
                    verify_auth_or_token=lambda user_id, password, token: None,
                    extract_text=lambda content: content if isinstance(content, str) else str(content),
                )

                await service.update_session_plan(
                    TeamBotPlanUpdateRequest(
                        user_id="alice",
                        session_id="default",
                        title="Implement runtime",
                        items=[{"step": "Patch agent", "status": "in_progress"}],
                    ),
                    None,
                )
                await service.update_session_todos(
                    TeamBotTodoUpdateRequest(
                        user_id="alice",
                        session_id="default",
                        items=[{"step": "Run tests", "status": "pending"}],
                    ),
                    None,
                )
                await service.record_verification(
                    TeamBotVerificationCreateRequest(
                        user_id="alice",
                        session_id="default",
                        title="Smoke test",
                        status="passed",
                        details="ok",
                    ),
                    None,
                )
                teambot_policy.save_tool_policy_config(
                    "alice",
                    {"tools": {"run_command": {"approval": "manual"}}},
                    project_root=tmpdir,
                )
                approval = runtime_store.create_tool_approval_request(
                    "alice",
                    "default",
                    approval_id="approval-1",
                    tool_name="run_command",
                    args={"command": "ls"},
                    request_reason="approve ls",
                )
                resolved = await service.resolve_tool_approval(
                    TeamBotApprovalResolutionRequest(
                        user_id="alice",
                        approval_id=approval.approval_id,
                        action="approve",
                        reason="ok",
                    ),
                    None,
                )
                runtime_view = await service.get_session_runtime("alice", "default", "", None)
                self.assertEqual(resolved["approval"]["status"], "approved")
                self.assertEqual(runtime_view["plan"]["title"], "Implement runtime")
                self.assertEqual(runtime_view["todos"]["items"][0]["step"], "Run tests")
                self.assertEqual(runtime_view["verifications"][0]["title"], "Smoke test")
                self.assertEqual(runtime_view["approvals"][0]["approval_id"], "approval-1")
            finally:
                store.DEFAULT_DB_PATH = original_db_path
                runtime_store.DEFAULT_DB_PATH = original_runtime_db_path
                teambot_policy.PROJECT_ROOT = original_policy_root


if __name__ == "__main__":
    unittest.main()
