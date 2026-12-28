"""Offline integration checks against the actual widget's usage-update entry point."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]


class UsageAgyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.bin) + ":/usr/bin:/bin",
            "XDG_CACHE_HOME": str(self.home / "cache"),
            "XDG_STATE_HOME": str(self.home / "state"),
            "XDG_CONFIG_HOME": str(self.home / "config"),
            "XDG_DATA_HOME": str(self.home / "data"),
            "AGY_TEST_LOG": str(self.home / "calls"),
            "AGY_TEST_MODE": "success",
            "PYTHONPATH": str(self.home),
        }
        # Fail the test if the collector tries any network connection.
        (self.home / "sitecustomize.py").write_text(
            "import os, socket\n"
            "def blocked(*a, **kw):\n"
            "    with open(os.path.join(os.environ['HOME'], 'network-attempt'), 'a') as f: f.write('blocked\\n')\n"
            "    raise AssertionError('unexpected network access')\n"
            "socket.socket.connect = blocked\n"
            "socket.create_connection = blocked\n"
        )
        self.executable("secret-tool", "#!/bin/sh\nexit 1\n")
        self.executable("omp", '#!/bin/sh\necho unexpected-omp >> "$AGY_TEST_LOG"\nexit 1\n')

    def executable(self, name, source):
        path = self.bin / name
        path.write_text(source)
        path.chmod(0o755)
        return path

    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def sign_in(self, home=None, email="main@example.test"):
        self.write_json((home or self.home) / ".gemini/antigravity-cli/antigravity-oauth-token-unified",
                        {"id_token_email": email, "user_tier": "Pro",
                         "token": {"access_token": "fake", "refresh_token": "fake"}})

    def install_cli(self):
        return self.executable("agy", """#!/usr/bin/python3
import json, os, sys
with open(os.environ["AGY_TEST_LOG"], "a") as f:
    f.write(json.dumps({"home": os.environ["HOME"], "args": sys.argv[1:],
                        "isolated": os.environ.get("AGY_CLI_FORCE_FILE_TOKEN_STORAGE")}) + "\\n")
mode = os.environ["AGY_TEST_MODE"]
if sys.argv[1:] == ["login", "--status"]:
    sys.exit(1)
if mode == "auth":
    print("Authentication required.", file=sys.stderr)
    sys.exit(1)
if mode == "network":
    print(json.dumps({"status": "ERROR", "error": "network unreachable"}))
    sys.exit(1)
if mode == "invalid":
    print("not json")
    sys.exit(0)
print(json.dumps({"status": "SUCCESS", "command": {"data": {"groups": [
    {"displayName": "Gemini", "buckets": [
     {"window": "5h", "remainingFraction": 0.75},
     {"window": "weekly", "remainingFraction": 0.5}]}]}}}))
""")

    def run_widget(self, force=True):
        args = [str(ROOT / "bin/usage-update"), "--limits-only"]
        if force:
            args.append("--force")
        subprocess.run([*args, "agy"], env=self.env, check=True, capture_output=True, text=True)
        self.assertFalse((self.home / "network-attempt").exists(), "collector attempted a direct network connection")
        return json.loads((self.home / "state/omarchy/agents/usage/agy.json").read_text())

    def calls(self):
        log = self.home / "calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_missing_cli_does_not_send_tokens(self):
        self.sign_in()
        record = self.run_widget()
        self.assertEqual(record["usageStatusText"], "Gemini limits unavailable")
        self.assertFalse(record["limits"])
        self.assertEqual(self.calls(), [])
        self.assertNotIn("fake", json.dumps(record))

    def test_registered_accounts_use_cli_with_isolated_home(self):
        self.sign_in()
        self.install_cli()
        secondary = self.home / "secondary"
        self.sign_in(secondary, "extra@example.test")
        self.write_json(self.home / "state/omarchy/agents/accounts/agy.json", {
            "active": "extra", "threshold": 80,
            "accounts": [{"id": "main", "primary": True, "label": "Main"},
                         {"id": "extra", "home": str(secondary), "label": "Extra"}]})
        record = self.run_widget()
        self.assertEqual(record["accountName"], "extra@example.test")
        self.assertEqual([v["percent"] for v in record["limits"]], [0.25, 0.5])
        self.assertEqual([a["active"] for a in record["accounts"]], [False, True])
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["home"], str(self.home))
        self.assertEqual(calls[1]["home"], str(secondary))
        self.assertEqual(calls[1]["isolated"], "1")
        self.assertIn("--no-server", calls[1]["args"])
        self.assertTrue(all("/usage" in c["args"] for c in calls))

    def test_missing_or_failed_cli_keeps_only_stale_cli_limits(self):
        self.sign_in()
        cli = self.install_cli()
        self.assertFalse(self.run_widget()["limitsStale"])
        self.env["AGY_TEST_MODE"] = "network"
        record = self.run_widget()
        self.assertTrue(record["retryAdvised"])
        self.assertTrue(record["limitsStale"])
        self.assertEqual(record["usageStatusText"], "Gemini limits unavailable")
        cli.unlink()
        record = self.run_widget(force=False)
        self.assertTrue(record["limitsStale"])
        self.assertEqual(record["usageStatusText"], "Gemini limits unavailable")

    def test_auth_and_unreadable_cli_results(self):
        self.sign_in()
        self.install_cli()
        self.env["AGY_TEST_MODE"] = "auth"
        self.assertEqual(self.run_widget()["usageStatusText"], "Sign-in expired")
        self.env["AGY_TEST_MODE"] = "invalid"
        record = self.run_widget()
        self.assertEqual(record["usageStatusText"], "Gemini limits unavailable")
        self.assertFalse(record["limits"])

    def test_other_harness_credentials_not_probed_and_local_stats_remain(self):
        self.write_json(self.home / ".pi/agent/auth.json", {
            "google-antigravity": {"type": "oauth", "access": "fake", "email": "pi@example.test"}})
        history = self.home / ".gemini/antigravity-cli/history.jsonl"
        history.parent.mkdir(parents=True)
        history.write_text(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(),
                                       "conversationId": "test"}) + "\n")
        record = self.run_widget()
        self.assertEqual(self.calls(), [])
        self.assertEqual(record["todayPrompts"], 1)
        self.assertFalse(record["limits"])
        self.assertNotIn("pi@example.test", json.dumps(record))


if __name__ == "__main__":
    unittest.main()
