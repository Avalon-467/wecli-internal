import asyncio
import contextlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

if "mcp.server.fastmcp" not in sys.modules:
    fastmcp_module = types.ModuleType("mcp.server.fastmcp")

    class FastMCP:
        def __init__(self, name):
            self.name = name

        def tool(self):
            def _decorator(fn):
                return fn

            return _decorator

        def run(self):
            return None

    fastmcp_module.FastMCP = FastMCP
    sys.modules["mcp.server.fastmcp"] = fastmcp_module

import teambot_subagents as store
import teambot_runtime_store as runtime_store
import mcp_teambot


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


class _FakeAsyncClient:
    def __init__(self, state, delay=0.0, *args, **kwargs):
        self.state = state
        self.delay = delay

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def post(self, url, headers=None, json=None):
        self.state["calls"].append((url, json))
        if url.endswith("/v1/chat/completions"):
            if self.delay:
                await asyncio.sleep(self.delay)
            return _FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "content": f"processed: {json['messages'][0]['content']}",
                            }
                        }
                    ]
                }
            )
        if url.endswith("/system_trigger"):
            self.state["callbacks"].append(json)
            return _FakeResponse({"status": "success"})
        if url.endswith("/session_history"):
            return _FakeResponse(
                {
                    "messages": [
                        {"role": "user", "content": "Inspect runtime"},
                        {
                            "role": "assistant",
                            "content": "processed: Inspect runtime",
                            "tool_calls": [{"name": "read_file"}],
                        },
                    ]
                }
            )
        if url.endswith("/cancel"):
            self.state["cancels"].append(json)
            return _FakeResponse({"status": "success", "cancelled": True})
        return _FakeResponse({"status": "success"})


class TeamBotOrchestrationFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.original_db_path = store.DEFAULT_DB_PATH
        self.original_runtime_db_path = runtime_store.DEFAULT_DB_PATH
        store.DEFAULT_DB_PATH = Path(self.tmpdir.name) / "teambot_subagents.db"
        runtime_store.DEFAULT_DB_PATH = Path(self.tmpdir.name) / "teambot_runtime.db"
        mcp_teambot._BACKGROUND_TASKS.clear()
        self.addAsyncCleanup(self._cleanup)

    async def _cleanup(self):
        for task in list(mcp_teambot._BACKGROUND_TASKS.values()):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        mcp_teambot._BACKGROUND_TASKS.clear()
        store.DEFAULT_DB_PATH = self.original_db_path
        runtime_store.DEFAULT_DB_PATH = self.original_runtime_db_path
        self.tmpdir.cleanup()

    async def test_background_spawn_completes_and_notifies_parent(self):
        state = {"calls": [], "callbacks": [], "cancels": []}

        def _client_factory(*args, **kwargs):
            return _FakeAsyncClient(state, delay=0.0)

        with patch.object(mcp_teambot, "_INTERNAL_TOKEN", "internal-token"), patch(
            "mcp_teambot.httpx.AsyncClient",
            new=_client_factory,
        ):
            result = await mcp_teambot.spawn_subagent(
                username="alice",
                task="Inspect runtime",
                agent_type="research",
                name="Researcher 1",
                wait=False,
                parent_session="parent-1",
            )
            self.assertIn("后台运行", result)

            task = mcp_teambot._BACKGROUND_TASKS["researcher-1"]
            await task

            listed = await mcp_teambot.list_subagents(username="alice")
            history = await mcp_teambot.get_subagent_history(
                username="alice",
                agent_ref="researcher-1",
                limit=4,
            )
            latest_run = runtime_store.get_latest_run_for_agent("alice", "researcher-1")

        self.assertIn("completed", listed)
        self.assertIn("processed: Inspect runtime", history)
        self.assertEqual(len(state["callbacks"]), 1)
        self.assertEqual(state["callbacks"][0]["session_id"], "parent-1")
        self.assertEqual(latest_run.status, "completed")

    async def test_cancel_subagent_stops_runtime_and_updates_registry(self):
        state = {"calls": [], "callbacks": [], "cancels": []}

        def _client_factory(*args, **kwargs):
            return _FakeAsyncClient(state, delay=0.2)

        with patch.object(mcp_teambot, "_INTERNAL_TOKEN", "internal-token"), patch(
            "mcp_teambot.httpx.AsyncClient",
            new=_client_factory,
        ):
            await mcp_teambot.spawn_subagent(
                username="alice",
                task="Long running work",
                agent_type="general",
                name="Long Runner",
                wait=False,
                parent_session="parent-1",
            )
            await asyncio.sleep(0.05)

            cancelled = await mcp_teambot.cancel_subagent(
                username="alice",
                agent_ref="long-runner",
                source_session="parent-1",
            )
            listed = await mcp_teambot.list_subagents(username="alice")

        self.assertIn("已取消", cancelled)
        self.assertIn("cancelled", listed)
        self.assertEqual(state["cancels"][0]["session_id"], "subagent__general__long-runner")

    async def test_recover_background_run_from_runtime_store(self):
        state = {"calls": [], "callbacks": [], "cancels": []}

        def _client_factory(*args, **kwargs):
            return _FakeAsyncClient(state, delay=0.0)

        record = store.create_subagent_record(
            agent_id="recover-me",
            user_id="alice",
            session_id="subagent__research__recover-me",
            agent_type="research",
            name="recover-me",
            description="recover",
            parent_session="parent-1",
            status="queued",
        )
        store.upsert_subagent(record)
        runtime_store.upsert_run(
            runtime_store.create_run_record(
                run_id="run-recover",
                user_id="alice",
                agent_id="recover-me",
                session_id="subagent__research__recover-me",
                parent_session="parent-1",
                agent_type="research",
                title="recover",
                input_text="Recover task",
                status="queued",
                timeout_seconds=30,
                max_turns=None,
                wait_mode=False,
            )
        )

        with patch.object(mcp_teambot, "_INTERNAL_TOKEN", "internal-token"), patch(
            "mcp_teambot.httpx.AsyncClient",
            new=_client_factory,
        ):
            await mcp_teambot._recover_background_runs("alice")
            await mcp_teambot._BACKGROUND_TASKS["recover-me"]

        latest_run = runtime_store.get_latest_run_for_agent("alice", "recover-me")
        self.assertEqual(latest_run.status, "completed")
        self.assertEqual(len(state["callbacks"]), 1)


if __name__ == "__main__":
    unittest.main()
