"""Start and stop the local API and Streamlit without touching other processes."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = Path(os.getenv("KPMG_RUN_DIR", ROOT / ".run")).resolve()
STATE_FILE = RUN_DIR / "services.json"


def _port(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if not 1 <= value <= 65535:
        raise ValueError(f"{name} must be between 1 and 65535")
    return value


def _port_in_use(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _process_start(pid: int) -> str | None:
    """Linux process start time prevents a recycled PID from being stopped."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, IndexError):
        return None


def _managed(service: dict) -> bool:
    pid = service.get("pid")
    started = service.get("started")
    if not isinstance(pid, int) or not isinstance(started, str):
        return False
    try:
        return _process_start(pid) == started and os.getpgid(pid) == pid
    except ProcessLookupError:
        return False


def _stop_service(service: dict) -> None:
    if not _managed(service):
        return
    pid = service["pid"]
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 5
    while _managed(service) and time.monotonic() < deadline:
        time.sleep(0.1)
    if _managed(service):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def stop() -> None:
    if not STATE_FILE.exists():
        print("No managed services are running.")
        return
    state = json.loads(STATE_FILE.read_text())
    for name in ("ui", "api"):
        if name in state:
            _stop_service(state[name])
    STATE_FILE.unlink()
    print("Stopped managed services.")


def _spawn(name: str, command: list[str], env: dict[str, str]) -> dict:
    path = RUN_DIR / f"{name}.log"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a") as log:
        process = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
    started = _process_start(process.pid)
    if started is None:
        raise RuntimeError(f"{name} exited immediately; see {path}")
    return {"pid": process.pid, "started": started}


def _wait_for(url: str, service: dict, log_path: Path) -> None:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if not _managed(service):
            raise RuntimeError(f"Service exited during startup; see {log_path}")
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            pass
        time.sleep(0.2)
    raise RuntimeError(f"Service did not become ready; see {log_path}")


def start() -> None:
    api_port = _port("KPMG_API_PORT", 8000)
    ui_port = _port("KPMG_UI_PORT", 8501)
    if api_port == ui_port:
        raise ValueError("API and UI ports must differ")
    RUN_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    RUN_DIR.chmod(0o700)
    if STATE_FILE.exists():
        old = json.loads(STATE_FILE.read_text())
        if all(_managed(old.get(name, {})) for name in ("api", "ui")):
            print(f"Already running: API http://127.0.0.1:{old['api_port']} "
                  f"and UI http://127.0.0.1:{old['ui_port']}")
            return
        if any(_managed(old.get(name, {})) for name in ("api", "ui")):
            raise RuntimeError("One managed service is still running; use make ocr-stop first")
        STATE_FILE.unlink()
    for name, port in (("API", api_port), ("UI", ui_port)):
        if _port_in_use(port):
            raise RuntimeError(f"{name} port {port} is already in use; choose another port or stop that service manually")

    env = os.environ.copy()
    services = {}
    try:
        services["api"] = _spawn("api", [
            sys.executable, "-m", "uvicorn", "kpmg.form_extraction.api:app",
            "--host", "127.0.0.1", "--port", str(api_port),
        ], env)
        _wait_for(f"http://127.0.0.1:{api_port}/health", services["api"], RUN_DIR / "api.log")
        env["EXTRACTION_API_URL"] = f"http://127.0.0.1:{api_port}"
        services["ui"] = _spawn("ui", [
            sys.executable, "-m", "streamlit", "run", "streamlit_app.py",
            "--server.address=127.0.0.1", f"--server.port={ui_port}",
            "--server.headless=true", "--browser.gatherUsageStats=false",
        ], env)
        _wait_for(f"http://127.0.0.1:{ui_port}/", services["ui"], RUN_DIR / "ui.log")
    except BaseException:
        for service in reversed(list(services.values())):
            _stop_service(service)
        raise

    STATE_FILE.write_text(json.dumps({**services, "api_port": api_port, "ui_port": ui_port}))
    STATE_FILE.chmod(0o600)
    print(f"API: http://127.0.0.1:{api_port}  UI: http://127.0.0.1:{ui_port}")
    print(f"Logs: {RUN_DIR}")


def main() -> int:
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if action == "start":
            start()
        elif action == "stop":
            stop()
        elif action == "restart":
            stop()
            start()
        elif action == "status":
            if not STATE_FILE.exists():
                print("No managed services are running.")
                return 1
            state = json.loads(STATE_FILE.read_text())
            if not all(_managed(state.get(name, {})) for name in ("api", "ui")):
                print("Managed services are not both running; use make ocr-restart.")
                return 1
            print(f"API: http://127.0.0.1:{state['api_port']}  UI: http://127.0.0.1:{state['ui_port']}")
        else:
            print("Usage: dev_server.py {start|stop|restart|status}", file=sys.stderr)
            return 2
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
