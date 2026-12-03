import json
import os
import tempfile
import unittest
from unittest.mock import patch

from rules_ui import REQUIRED_UI_PORT, RuleRepository, route_status


class RuleRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config_path = os.path.join(self.directory.name, "config.json")
        self.rules_path = os.path.join(self.directory.name, "rules.json")
        with open(self.config_path, "w", encoding="utf-8") as file:
            json.dump(
                {
                    "services": [
                        {"name": "poetica", "listen_port": 5001, "http": True}
                    ],
                    "global_config": {
                        "ui": {
                            "listen_host": "0.0.0.0",
                            "listen_port": REQUIRED_UI_PORT,
                            "username": "admin",
                            "password": "test-password",
                        }
                    },
                },
                file,
            )
        with open(self.rules_path, "w", encoding="utf-8") as file:
            json.dump({"version": 1, "services": {}}, file)
        self.repository = RuleRepository(self.config_path, self.rules_path)

    def tearDown(self):
        self.directory.cleanup()

    def test_add_toggle_and_delete(self):
        rule = self.repository.add("poetica", "login")
        self.assertTrue(rule["enabled"])
        self.assertEqual(
            self.repository.read()["services"]["poetica"][0]["pattern"], "login"
        )

        toggled = self.repository.toggle("poetica", rule["id"])
        self.assertFalse(toggled["enabled"])

        self.repository.delete("poetica", rule["id"])
        self.assertEqual(self.repository.read()["services"]["poetica"], [])

    def test_rejects_duplicate_unknown_and_multiline_patterns(self):
        self.repository.add("poetica", "Login")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.repository.add("poetica", "login")
        with self.assertRaisesRegex(ValueError, "unknown service"):
            self.repository.add("other", "login")
        with self.assertRaisesRegex(ValueError, "one line"):
            self.repository.add("poetica", "log\nin")

    def test_ui_credentials_and_fixed_port_come_from_config(self):
        settings = self.repository.ui_settings()
        self.assertEqual(settings["username"], "admin")
        self.assertEqual(settings["password"], "test-password")
        self.assertEqual(settings["port"], 10005)
        self.assertEqual(settings["host"], "0.0.0.0")

    @patch("rules_ui.socket.create_connection")
    def test_route_status_requires_target_proxy_and_nginx(self, connect):
        connect.return_value.__enter__.return_value = object()
        status = route_status(
            {
                "target_ip": "poetica",
                "target_port": 5001,
                "listen_port": 5001,
            }
        )
        self.assertEqual(status, {"target": True, "proxy": True, "nginx": True, "ready": True})
        self.assertEqual(connect.call_count, 3)


if __name__ == "__main__":
    unittest.main()
