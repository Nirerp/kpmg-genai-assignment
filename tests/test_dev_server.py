"""Exercise the local launcher without touching a developer's running services."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "dev_server.py"


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_for_health(port):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                return response.status
        except OSError:
            time.sleep(0.1)
    raise AssertionError("API did not become ready")


class DevServerTests(unittest.TestCase):
    def run_launcher(self, action, run_dir, api_port, ui_port):
        env = os.environ.copy()
        env.update(KPMG_RUN_DIR=str(run_dir), KPMG_API_PORT=str(api_port), KPMG_UI_PORT=str(ui_port))
        return subprocess.run(
            [sys.executable, str(LAUNCHER), action],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=45,
        )

    def test_start_restart_and_stop_manage_only_their_own_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            api_port, ui_port = free_port(), free_port()
            while ui_port == api_port:
                ui_port = free_port()
            try:
                started = self.run_launcher("start", run_dir, api_port, ui_port)
                self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                self.assertEqual(wait_for_health(api_port), 200)
                with urlopen(f"http://127.0.0.1:{ui_port}/", timeout=2) as response:
                    self.assertEqual(response.status, 200)
                original = json.loads((run_dir / "services.json").read_text())

                restarted = self.run_launcher("restart", run_dir, api_port, ui_port)
                self.assertEqual(restarted.returncode, 0, restarted.stdout + restarted.stderr)
                self.assertEqual(wait_for_health(api_port), 200)
                current = json.loads((run_dir / "services.json").read_text())
                self.assertNotEqual(current["api"]["pid"], original["api"]["pid"])
            finally:
                stopped = self.run_launcher("stop", run_dir, api_port, ui_port)
            self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
            self.assertFalse((run_dir / "services.json").exists())

    def test_occupied_port_is_rejected_without_stopping_unmanaged_api(self):
        with tempfile.TemporaryDirectory() as directory:
            api_port, ui_port = free_port(), free_port()
            while ui_port == api_port:
                ui_port = free_port()
            unmanaged = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "kpmg.form_extraction.api:app",
                 "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                self.assertEqual(wait_for_health(api_port), 200)
                stopped = self.run_launcher("stop", Path(directory), api_port, ui_port)
                self.assertEqual(stopped.returncode, 0)
                blocked = self.run_launcher("start", Path(directory), api_port, ui_port)
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn("already in use", blocked.stderr)
                self.assertIsNone(unmanaged.poll())
            finally:
                unmanaged.terminate()
                unmanaged.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
