"""Managed chatbot launcher must leave unrelated local processes alone."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "chat_server.py"


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class ChatServerTests(unittest.TestCase):
    def run_launcher(self, action, run_dir, api_port, ui_port):
        env = os.environ.copy()
        env.update(KPMG_RUN_DIR=str(run_dir), KPMG_CHAT_API_PORT=str(api_port),
                   KPMG_CHAT_UI_PORT=str(ui_port))
        return subprocess.run([sys.executable, str(LAUNCHER), action],
                              cwd=ROOT, env=env, capture_output=True,
                              text=True, timeout=45)

    def test_start_status_and_stop_own_processes(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            api_port, ui_port = free_port(), free_port()
            while ui_port == api_port:
                ui_port = free_port()
            try:
                started = self.run_launcher("start", run_dir, api_port, ui_port)
                self.assertEqual(started.returncode, 0, started.stderr)
                with urlopen(f"http://127.0.0.1:{api_port}/health") as response:
                    self.assertEqual(response.status, 200)
                with urlopen(f"http://127.0.0.1:{ui_port}/") as response:
                    self.assertEqual(response.status, 200)
                status = self.run_launcher("status", run_dir, api_port, ui_port)
                self.assertIn(str(ui_port), status.stdout)
                state = json.loads((run_dir / "chat-services.json").read_text())
                self.assertIn("api", state)
                self.assertIn("ui", state)
            finally:
                stopped = self.run_launcher("stop", run_dir, api_port, ui_port)
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertFalse((run_dir / "chat-services.json").exists())


if __name__ == "__main__":
    unittest.main()
