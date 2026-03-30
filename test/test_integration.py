import sys
import types
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import front


class _MockJsonResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class FrontendIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        front.app.config.update(TESTING=True)

    def setUp(self):
        self.client = front.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = "integration-user"

    def test_studio_page_renders_shell_and_settings_modal(self):
        response = self.client.get("/studio", environ_overrides={"REMOTE_ADDR": "127.0.0.1"})
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('class="page-tab active" id="tab-chat"', html)
        self.assertIn('id="page-chat" class="chat-page" style="display:flex;"', html)
        self.assertIn('id="tab-orchestrate"', html)
        self.assertIn('id="settings-modal"', html)
        self.assertIn('id="oasis-chat-workspace-switcher"', html)
        self.assertIn('id="oasis-chat-graph-host"', html)
        self.assertIn("/static/js/orchestration.js", html)
        self.assertIn("/static/js/tinyfish-live-shared.js", html)

    def test_proxy_settings_full_get_forwards_user_context(self):
        with mock.patch.object(
            front.requests,
            "get",
            return_value=_MockJsonResponse({"settings": {"LLM_MODEL": "gpt-5.4"}}, 200),
        ) as mock_get:
            response = self.client.get("/proxy_settings_full")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["settings"]["LLM_MODEL"], "gpt-5.4")
        mock_get.assert_called_once()
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["params"], {"user_id": "integration-user"})
        self.assertEqual(kwargs["headers"], {"X-Internal-Token": front.INTERNAL_TOKEN})
        self.assertEqual(kwargs["timeout"], 10)

    def test_proxy_settings_full_post_merges_session_user_id(self):
        with mock.patch.object(
            front.requests,
            "post",
            return_value=_MockJsonResponse({"status": "success", "updated": ["LLM_MODEL"]}, 200),
        ) as mock_post:
            response = self.client.post(
                "/proxy_settings_full",
                json={"settings": {"LLM_MODEL": "gpt-5.4"}},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "success")
        _, kwargs = mock_post.call_args
        self.assertEqual(
            kwargs["json"],
            {
                "settings": {"LLM_MODEL": "gpt-5.4"},
                "user_id": "integration-user",
            },
        )
        self.assertEqual(kwargs["headers"], {"X-Internal-Token": front.INTERNAL_TOKEN})

    def test_proxy_openclaw_sessions_forwards_filter_and_preserves_shape(self):
        with mock.patch.object(
            front.requests,
            "get",
            return_value=_MockJsonResponse({"available": True, "agents": []}, 200),
        ) as mock_get:
            response = self.client.get("/proxy_openclaw_sessions?filter=main")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"available": True, "agents": []})
        mock_get.assert_called_once()
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["params"], {"filter": "main"})
        self.assertEqual(kwargs["timeout"], 10)

    def test_tinyfish_status_sync_polls_before_returning_overview(self):
        overview = {
            "config": {"api_key_configured": True, "targets_path_exists": True},
            "pending_runs": 0,
            "recent_runs": [],
            "sites": [],
            "recent_changes": [],
        }
        with mock.patch.object(front, "poll_pending_runs_once") as mock_poll, mock.patch.object(
            front, "get_monitor_overview", return_value=overview
        ) as mock_overview:
            response = self.client.get("/api/tinyfish/status?sync=1&runs=5&changes=7&sites=3&snapshots=2")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        mock_poll.assert_called_once_with()
        mock_overview.assert_called_once_with(
            recent_change_limit=7,
            recent_run_limit=5,
            latest_site_limit=3,
            snapshots_per_site=2,
        )

    def test_export_openclaw_config_falls_back_to_saved_masked_values(self):
        stub_module = types.SimpleNamespace(
            export_llm_config_to_openclaw=mock.Mock(
                return_value={"ok": True, "model_ref": "openai/gpt-5.4"}
            )
        )
        payload = {
            "api_key": "****masked****",
            "base_url": "",
            "model": "",
            "provider": "",
        }
        saved = {
            "api_key": "saved-key",
            "base_url": "https://api.openai.com",
            "model": "gpt-5.4",
            "provider": "openai",
        }

        with mock.patch("shutil.which", return_value="/usr/local/bin/openclaw"), mock.patch.object(
            front, "_read_saved_teamclaw_llm_config", return_value=saved
        ), mock.patch.dict(sys.modules, {"configure_openclaw": stub_module}):
            response = self.client.post("/api/export_openclaw_config", json=payload)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        stub_module.export_llm_config_to_openclaw.assert_called_once_with(
            api_key="saved-key",
            base_url="https://api.openai.com",
            model="gpt-5.4",
            provider="openai",
        )

    def test_save_current_user_password_persists_hashed_credential(self):
        captured = {}

        def _capture_write(users):
            captured["users"] = dict(users)

        with mock.patch.object(front, "_load_users_json", return_value={}), mock.patch.object(
            front, "_write_users_json", side_effect=_capture_write
        ) as mock_write:
            response = self.client.post(
                "/api/current_user/password",
                json={"password": "temporary-secret"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "ok": True,
                "user_id": "integration-user",
                "status": "created",
                "has_password": True,
            },
        )
        self.assertEqual(
            captured["users"],
            {"integration-user": front._hash_password("temporary-secret")},
        )
        mock_write.assert_called_once()


if __name__ == "__main__":
    unittest.main()
