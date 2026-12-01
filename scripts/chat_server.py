"""Manage the medical-chat API and Gradio UI as a separate local stack."""

import json
import os
import sys

from dev_server import (ROOT, RUN_DIR, _managed, _port, _port_in_use,
                        _spawn, _stop_service, _wait_for)


STATE_FILE = RUN_DIR / "chat-services.json"


def stop() -> None:
    if not STATE_FILE.exists():
        print("No managed chat services are running.")
        return
    state = json.loads(STATE_FILE.read_text())
    for name in ("ui", "api"):
        if name in state:
            _stop_service(state[name])
    STATE_FILE.unlink()
    print("Stopped managed chat services.")


def start() -> None:
    api_port = _port("KPMG_CHAT_API_PORT", 8001)
    ui_port = _port("KPMG_CHAT_UI_PORT", 7860)
    if api_port == ui_port:
        raise ValueError("Chat API and UI ports must differ")
    RUN_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    RUN_DIR.chmod(0o700)
    if STATE_FILE.exists():
        old = json.loads(STATE_FILE.read_text())
        if all(_managed(old.get(name, {})) for name in ("api", "ui")):
            print(f"Already running: API http://127.0.0.1:{old['api_port']} "
                  f"and UI http://127.0.0.1:{old['ui_port']}")
            return
        if any(_managed(old.get(name, {})) for name in ("api", "ui")):
            raise RuntimeError("One managed chat service is still running; use make chat-stop")
        STATE_FILE.unlink()
    for name, port in (("Chat API", api_port), ("Chat UI", ui_port)):
        if _port_in_use(port):
            raise RuntimeError(f"{name} port {port} is already in use")

    env = os.environ.copy()
    services = {}
    try:
        services["api"] = _spawn("chat-api", [
            sys.executable, "-m", "uvicorn", "kpmg.medical_chat.api:app",
            "--host", "127.0.0.1", "--port", str(api_port),
            "--no-access-log", "--log-level", "warning",
        ], env)
        _wait_for(f"http://127.0.0.1:{api_port}/health", services["api"],
                  RUN_DIR / "chat-api.log")
        env["MEDICAL_CHAT_API_URL"] = f"http://127.0.0.1:{api_port}"
        env["MEDICAL_CHAT_UI_PORT"] = str(ui_port)
        services["ui"] = _spawn("chat-ui", [
            sys.executable, "medical_chat_app.py",
        ], env)
        _wait_for(f"http://127.0.0.1:{ui_port}/", services["ui"],
                  RUN_DIR / "chat-ui.log")
    except BaseException:
        for service in reversed(list(services.values())):
            _stop_service(service)
        raise

    STATE_FILE.write_text(json.dumps({**services, "api_port": api_port,
                                      "ui_port": ui_port}))
    STATE_FILE.chmod(0o600)
    print(f"Chat API: http://127.0.0.1:{api_port}  UI: http://127.0.0.1:{ui_port}")
    print(f"Logs: {RUN_DIR / 'chat-api.log'} and {RUN_DIR / 'chat-ui.log'}")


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
                print("No managed chat services are running.")
                return 1
            state = json.loads(STATE_FILE.read_text())
            if not all(_managed(state.get(name, {})) for name in ("api", "ui")):
                print("Managed chat services are not both running; use make chat-restart.")
                return 1
            print(f"Chat API: http://127.0.0.1:{state['api_port']}  "
                  f"UI: http://127.0.0.1:{state['ui_port']}")
        else:
            print("Usage: chat_server.py {start|stop|restart|status}", file=sys.stderr)
            return 2
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
