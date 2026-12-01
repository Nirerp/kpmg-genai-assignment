"""Client-state adapter for the medical-chat Gradio page."""

import html
import json
import os

import httpx


DEFAULT_STATE = {
    "phase": "collect", "profile": {}, "confirmed": False,
    "awaiting_confirmation": False, "history": [], "transcript": [],
    "citations": [],
}


def _state(raw: str) -> dict:
    if not raw:
        return dict(DEFAULT_STATE)
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("history"), list) \
            or not isinstance(data.get("transcript"), list):
        raise ValueError("Invalid browser state")
    return data


def _sources(citations: list[dict]) -> str:
    if not citations:
        return "No sources for this turn."
    lines = []
    for number, source in enumerate(citations, 1):
        title = html.escape(str(source.get("service", "Source")))
        excerpt = html.escape(str(source.get("excerpt", "")))
        location = html.escape(str(source.get("source_file", "")))
        row = source.get("source_row")
        location += f" · row {html.escape(str(row))}" if row is not None else ""
        lines.append(f"<li><strong>{title}</strong> · {location}<br>"
                     f"<span dir='auto'>{excerpt}</span></li>")
    return ("<section class='answer-sources'><strong>Sources / מקורות</strong>"
            f"<ol>{''.join(lines)}</ol></section>")


def _chat_messages(transcript: list[dict]) -> list[dict]:
    messages = []
    for turn in transcript:
        content = turn["content"]
        if turn["role"] == "assistant" and turn.get("citations"):
            content = f"{content}\n\n{_sources(turn['citations'])}"
        messages.append({"role": turn["role"], "content": content})
    return messages


def render_state(raw: str) -> tuple[list[dict], str, str, str]:
    try:
        state = _state(raw)
    except (ValueError, TypeError):
        return [], json.dumps(DEFAULT_STATE), "", "Browser state was reset."
    return (_chat_messages(state["transcript"]), json.dumps(state, ensure_ascii=False),
            _sources(state.get("citations", [])),
            "Q&A" if state.get("phase") == "qa" else "Collecting details")


def send_turn(message: str, raw: str, client: httpx.Client | None = None
              ) -> tuple[list[dict], str, str, str, str]:
    try:
        state = _state(raw)
    except (ValueError, TypeError):
        state = dict(DEFAULT_STATE)
    if not message or not message.strip():
        return (_chat_messages(state["transcript"]), json.dumps(state, ensure_ascii=False),
                _sources(state.get("citations", [])), "Enter a message.", message)

    payload = {"phase": state["phase"], "message": message.strip(),
               "profile": state["profile"], "confirmed": state["confirmed"],
               "awaiting_confirmation": state.get("awaiting_confirmation", False),
               "history": state["history"][-40:]}
    api_url = os.getenv("MEDICAL_CHAT_API_URL", "http://127.0.0.1:8001")
    try:
        if client is None:
            with httpx.Client(base_url=api_url, timeout=60) as active:
                response = active.post("/v1/medical-chat/turn", json=payload)
        else:
            response = client.post("/v1/medical-chat/turn", json=payload)
        response.raise_for_status()
        result = response.json()
        reply = result["reply"]
        transcript = (state["transcript"] + [
            {"role": "user", "content": message.strip()},
            {"role": "assistant", "content": reply,
             "citations": result.get("citations", [])},
        ])[-80:]
        history = [] if state["phase"] == "collect" and result["phase"] == "qa" else (
            state["history"] + [
                {"role": "user", "content": message.strip()},
                {"role": "assistant", "content": reply},
            ])[-40:]
        updated = {"phase": result["phase"], "profile": result["profile"],
                   "confirmed": result["confirmed"],
                   "awaiting_confirmation": result.get("awaiting_confirmation", False),
                   "history": history, "transcript": transcript,
                   "citations": result.get("citations", [])}
        if "_request_token" in state:
            updated["_request_token"] = state["_request_token"]
        return (_chat_messages(transcript), json.dumps(updated, ensure_ascii=False),
                _sources(updated["citations"]),
                f"{'Q&A' if updated['phase'] == 'qa' else 'Collecting details'} · "
                f"Request {result['request_id']}", "")
    except (httpx.HTTPError, ValueError, KeyError) as error:
        request_id = ""
        if isinstance(error, httpx.HTTPStatusError):
            request_id = error.response.headers.get("X-Request-ID", "")
        detail = "The chat service could not complete this turn."
        if isinstance(error, httpx.ConnectError):
            detail = "Cannot connect to the chat API. Start the API and try again."
        elif isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 409:
            detail = "Confirm your details before asking a service question."
        status = f"{detail} Request {request_id}".strip()
        return (_chat_messages(state["transcript"]), json.dumps(state, ensure_ascii=False),
                _sources(state.get("citations", [])), status, message)
