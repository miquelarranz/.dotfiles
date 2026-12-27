import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "claude/.claude/skills/verify/scripts/agent-chrome.sh"

# Stands in for Chrome: serves /json/version on the debug port.
FAKE = f"""#!{sys.executable}
import http.server, json, os, sys
headless = "--headless=new" in sys.argv
if headless and os.environ.get("FAKE_NO_HEADLESS"):
    sys.exit(1)
port = int(next(a for a in sys.argv if a.startswith("--remote-debugging-port=")).split("=")[1])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({{"User-Agent": "HeadlessChrome" if headless else "Chrome"}}).encode())
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


class AgentChrome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Path(tmp.name) / "chrome"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.env = {**os.environ, "AGENT_CHROME_PORT": str(port), "AGENT_CHROME_BIN": str(fake),
                    "AGENT_CHROME_PROFILE": str(Path(tmp.name) / "profile")}
        self.env.pop("AGENT_CHROME_HEADLESS", None)
        self.addCleanup(self.run_script, "--stop")

    def run_script(self, *args, **env):
        return subprocess.run(["bash", str(SCRIPT), *args], env={**self.env, **env},
                              capture_output=True, text=True, timeout=60)

    def test_starts_headless_by_default_and_is_safe_to_repeat(self):
        self.assertIn("started headless", self.run_script().stdout)
        self.assertIn("already running", self.run_script().stdout)

    def test_opens_a_window_when_headless_does_not_start(self):
        r = self.run_script(FAKE_NO_HEADLESS="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("opening a visible window", r.stderr)
        self.assertIn("started with a window", r.stdout)

    def test_show_and_the_env_switch_open_a_window(self):
        self.assertIn("started with a window", self.run_script("--show").stdout)
        self.run_script("--stop")
        self.assertIn("started with a window", self.run_script(AGENT_CHROME_HEADLESS="0").stdout)

    def test_show_asks_to_stop_a_headless_one_first(self):
        self.run_script()
        r = self.run_script("--show")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--stop first", r.stderr)
        self.assertIn("stopped", self.run_script("--stop").stdout)
        self.assertIn("started with a window", self.run_script("--show").stdout)

    def test_stop_when_nothing_runs(self):
        r = self.run_script("--stop")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "agent chrome is not running"))


if __name__ == "__main__":
    unittest.main()
