import json
import os
import threading
from dataclasses import dataclass
from urllib.parse import unquote_to_bytes


MAX_DECODE_PASSES = 4
MAX_PATTERN_LENGTH = 1024


@dataclass(frozen=True)
class StringRule:
    id: str
    pattern: str
    enabled: bool = True


def message_variants(raw: bytes) -> tuple[bytes, ...]:
    """Return raw and repeatedly URL-decoded, ASCII-case-folded messages."""
    variants = []
    current = raw.lower()
    for _ in range(MAX_DECODE_PASSES + 1):
        if current not in variants:
            variants.append(current)
        decoded = unquote_to_bytes(current)
        if decoded == current:
            break
        current = decoded.lower()
    return tuple(variants)


class RuleStore:
    """Small mtime-cached reader for declarative per-service string rules."""

    def __init__(self, path: str):
        self.path = path
        self._signature = None
        self._rules: dict[str, tuple[StringRule, ...]] = {}
        self._lock = threading.Lock()

    def _file_signature(self):
        try:
            stat = os.stat(self.path)
            return (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            return None

    def _load(self) -> dict[str, tuple[StringRule, ...]]:
        with open(self.path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        parsed: dict[str, tuple[StringRule, ...]] = {}
        services = payload.get("services", {})
        if not isinstance(services, dict):
            raise ValueError("rules.services must be an object")

        for service, entries in services.items():
            if not isinstance(service, str) or not isinstance(entries, list):
                continue
            rules = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                rule_id = entry.get("id")
                pattern = entry.get("pattern")
                enabled = entry.get("enabled", True)
                if not isinstance(rule_id, str) or not rule_id:
                    continue
                if (
                    not isinstance(pattern, str)
                    or not pattern
                    or len(pattern) > MAX_PATTERN_LENGTH
                ):
                    continue
                if not isinstance(enabled, bool):
                    continue
                rules.append(StringRule(rule_id, pattern, enabled))
            parsed[service] = tuple(rules)
        return parsed

    def rules(self) -> dict[str, tuple[StringRule, ...]]:
        signature = self._file_signature()
        if signature == self._signature:
            return self._rules

        with self._lock:
            signature = self._file_signature()
            if signature == self._signature:
                return self._rules
            if signature is None:
                self._rules = {}
                self._signature = None
                return self._rules
            try:
                loaded = self._load()
            except Exception as error:
                # Keep the last valid ruleset on a partial/invalid UI write.
                print(f"Rules reload failed: {error}")
                return self._rules
            self._rules = loaded
            self._signature = signature
            return self._rules

    def match(self, service: str, raw: bytes) -> StringRule | None:
        variants = message_variants(raw)
        for rule in self.rules().get(service, ()):
            if not rule.enabled:
                continue
            needle = rule.pattern.encode("utf-8").lower()
            if any(needle in candidate for candidate in variants):
                return rule
        return None
