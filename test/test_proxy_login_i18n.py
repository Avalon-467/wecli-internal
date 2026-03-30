import sys
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import front


class ProxyLoginI18nTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        front.app.config.update(TESTING=True)

    def setUp(self):
        self.client = front.app.test_client()

    def test_local_login_without_username_returns_bilingual_error(self):
        response = self.client.post(
            "/proxy_login",
            json={"user_id": "", "password": ""},
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json(),
            {
                "error": "请输入用户名 / Username required",
                "error_code": "user_id_required",
            },
        )

    def test_remote_login_without_password_returns_bilingual_error(self):
        response = self.client.post(
            "/proxy_login",
            json={"user_id": "alice", "password": ""},
            environ_overrides={"REMOTE_ADDR": "203.0.113.10"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json(),
            {
                "error": "请输入密码 / Password required",
                "error_code": "password_required",
            },
        )

    def test_remote_login_without_username_prefers_username_error(self):
        response = self.client.post(
            "/proxy_login",
            json={"user_id": "", "password": ""},
            environ_overrides={"REMOTE_ADDR": "203.0.113.10"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json(),
            {
                "error": "请输入用户名 / Username required",
                "error_code": "user_id_required",
            },
        )

    @mock.patch.object(front, "_user_exists_in_users_json", return_value=False)
    def test_local_no_password_login_returns_mode_and_password_state(self, _mock_exists):
        response = self.client.post(
            "/proxy_login",
            json={"user_id": "alice", "password": ""},
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "ok": True,
                "user_id": "alice",
                "mode": "local_no_password",
                "has_password": False,
            },
        )

    @mock.patch.object(front, "_user_exists_in_users_json", return_value=False)
    def test_remote_password_login_for_passwordless_user_returns_localized_code(self, _mock_exists):
        response = self.client.post(
            "/proxy_login",
            json={"user_id": "alice", "password": "secret"},
            environ_overrides={"REMOTE_ADDR": "203.0.113.10"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.get_json(),
            {
                "error": (
                    "用户 'alice' 未设置密码，无法使用密码登录。"
                    "请先使用「本机免密登录」，再到设置页为这个用户名创建密码。"
                    " / User 'alice' does not have a password configured, so password login is unavailable. "
                    "Use Local No-Password Login first, then create a password for this username in Settings."
                ),
                "error_code": "password_login_not_available",
                "user_id": "alice",
            },
        )


if __name__ == "__main__":
    unittest.main()
