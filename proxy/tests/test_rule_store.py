import json
import os
import tempfile
import unittest

from src.rule_store import RuleStore


class RuleStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.directory.name, "rules.json")
        self.write(
            {
                "version": 1,
                "services": {
                    "poetica": [
                        {"id": "traversal", "pattern": "../", "enabled": True},
                        {"id": "login", "pattern": "login", "enabled": True},
                        {"id": "disabled", "pattern": "secret", "enabled": False},
                    ]
                },
            }
        )
        self.store = RuleStore(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def write(self, payload):
        with open(self.path, "w", encoding="utf-8") as file:
            json.dump(payload, file)

    def test_literal_and_case_insensitive_match(self):
        match = self.store.match("poetica", b"GET /LOGIN HTTP/1.1\r\n\r\n")
        self.assertEqual(match.id, "login")

    def test_encoded_and_double_encoded_match(self):
        for target in (b"/%2e%2e%2fetc/passwd", b"/%252e%252e%252fetc/passwd"):
            with self.subTest(target=target):
                match = self.store.match(
                    "poetica", b"GET " + target + b" HTTP/1.1\r\n\r\n"
                )
                self.assertEqual(match.id, "traversal")

    def test_scans_headers_and_body(self):
        match = self.store.match(
            "poetica", b"POST / HTTP/1.1\r\nX-Probe: ../\r\n\r\nlogin"
        )
        self.assertEqual(match.id, "traversal")

    def test_disabled_and_other_service_do_not_match(self):
        self.assertIsNone(self.store.match("poetica", b"GET /secret HTTP/1.1\r\n\r\n"))
        self.assertIsNone(self.store.match("other", b"GET /login HTTP/1.1\r\n\r\n"))

    def test_invalid_reload_keeps_last_valid_rules(self):
        self.assertIsNotNone(self.store.match("poetica", b"GET /login HTTP/1.1\r\n\r\n"))
        with open(self.path, "w", encoding="utf-8") as file:
            file.write("{")
        self.assertIsNotNone(self.store.match("poetica", b"GET /login HTTP/1.1\r\n\r\n"))


if __name__ == "__main__":
    unittest.main()
