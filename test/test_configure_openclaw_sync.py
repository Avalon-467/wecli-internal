import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = ROOT / "selfskill" / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import configure_openclaw as co  # noqa: E402


class ConfigureOpenClawSyncTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)

        root = Path(self.tempdir.name)
        self.env_path = root / "config" / ".env"
        self.env_path.parent.mkdir(parents=True, exist_ok=True)

        self.openclaw_home = root / ".openclaw"
        self.openclaw_home.mkdir(parents=True, exist_ok=True)
        self.config_path = self.openclaw_home / "openclaw.json"

        self.original_env_path = co.ENV_PATH
        self.original_openclaw_home = co.OPENCLAW_HOME
        self.original_config_path = co.OPENCLAW_CONFIG_PATH

        co.ENV_PATH = str(self.env_path)
        co.OPENCLAW_HOME = str(self.openclaw_home)
        co.OPENCLAW_CONFIG_PATH = str(self.config_path)

        self.addCleanup(self._restore_paths)

        self.runtime_patcher = mock.patch.object(co, "detect_gateway_runtime", return_value="stopped")
        self.runtime_patcher.start()
        self.addCleanup(self.runtime_patcher.stop)

    def _restore_paths(self):
        co.ENV_PATH = self.original_env_path
        co.OPENCLAW_HOME = self.original_openclaw_home
        co.OPENCLAW_CONFIG_PATH = self.original_config_path

    def _write_openclaw_config(self, data):
        self.config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _read_openclaw_config(self):
        return json.loads(self.config_path.read_text(encoding="utf-8"))

    def test_detect_llm_config_prefers_effective_openai_env_key(self):
        self._write_openclaw_config(
            {
                "env": {"OPENAI_API_KEY": "env-openai-key"},
                "models": {
                    "providers": {
                        "openai": {
                            "baseUrl": "https://api.openai.com/v1",
                            "apiKey": "provider-openai-key",
                            "api": "openai-completions",
                            "models": [{"id": "gpt-5.4", "name": "gpt-5.4"}],
                        }
                    }
                },
                "agents": {"defaults": {"model": {"primary": "openai/gpt-5.4"}}},
            }
        )

        detected = co.detect_llm_config_from_openclaw()

        self.assertEqual(detected["LLM_API_KEY"], "env-openai-key")
        self.assertEqual(detected["LLM_BASE_URL"], "https://api.openai.com")
        self.assertEqual(detected["LLM_MODEL"], "gpt-5.4")
        self.assertEqual(detected["LLM_PROVIDER"], "openai")

    def test_export_openai_config_updates_provider_and_env_key(self):
        self._write_openclaw_config(
            {
                "env": {"OPENAI_API_KEY": "old-env-key"},
                "models": {
                    "providers": {
                        "openai": {
                            "baseUrl": "https://api.openai.com/v1",
                            "apiKey": "old-provider-key",
                            "api": "openai-completions",
                            "models": [],
                        }
                    }
                },
                "agents": {"defaults": {"model": {"primary": "openai/old-model"}, "models": {}}},
            }
        )

        result = co.export_llm_config_to_openclaw(
            api_key="new-openai-key",
            base_url="https://api.openai.com",
            model="gpt-5.4",
            provider="openai",
        )
        saved = self._read_openclaw_config()

        self.assertTrue(result["ok"])
        self.assertEqual(saved["env"]["OPENAI_API_KEY"], "new-openai-key")
        self.assertEqual(saved["models"]["providers"]["openai"]["apiKey"], "new-openai-key")
        self.assertEqual(saved["models"]["providers"]["openai"]["baseUrl"], "https://api.openai.com/v1")
        self.assertEqual(saved["agents"]["defaults"]["model"]["primary"], "openai/gpt-5.4")

        models = saved["models"]["providers"]["openai"]["models"]
        self.assertIn("gpt-5.4", [entry["id"] for entry in models])


if __name__ == "__main__":
    unittest.main()
