"""Client-state adapter for the medical-chat Gradio page."""

from copy import deepcopy
import html
import json
import os
import re
import unicodedata

import httpx


WELCOME_MESSAGE = (
    "Hi! I can help you find medical services. Share all your details in one "
    "message, or start anywhere and we can go step by step.\n"
    "שלום! אפשר לשלוח את כל הפרטים בהודעה אחת, או להתחיל בפרט אחד ולהתקדם יחד."
)
DEFAULT_STATE = {
    "phase": "collect", "profile": {}, "confirmed": False,
    "awaiting_confirmation": False, "history": [],
    "transcript": [{"role": "assistant", "content": WELCOME_MESSAGE}],
    "citations": [],
}


def _state(raw: str) -> dict:
    if not raw:
        return deepcopy(DEFAULT_STATE)
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("history"), list) \
            or not isinstance(data.get("transcript"), list):
        raise ValueError("Invalid browser state")
    return data


def _text_direction(value: str) -> str:
    for character in value:
        direction = unicodedata.bidirectional(character)
        if direction in {"R", "AL"}:
            return "rtl"
        if direction == "L":
            return "ltr"
    return "ltr"


def _message_text(value: str) -> str:
    escaped = html.escape(value).replace("\n", "<br>")
    escaped = re.sub(r"\[(\d+)\]", lambda match:
                     f"<bdi dir='ltr'>[{match.group(1)}]</bdi>", escaped)
    return f'<div class="chat-text" dir="auto">{escaped}</div>'


def _sources(citations: list[dict], direction: str = "ltr") -> str:
    if not citations:
        return "No sources for this turn."
    lines = []
    for source in citations:
        title = html.escape(str(source.get("service", "Source")))
        excerpt = html.escape(str(source.get("excerpt", "")))
        location = html.escape(str(source.get("source_file", "")))
        row = source.get("source_row")
        row_label = "שורה" if direction == "rtl" else "row"
        location = f"<bdi dir='ltr'>{location}</bdi>"
        if row is not None:
            location += f" · {row_label} {html.escape(str(row))}"
        lines.append(f"<li><strong dir='auto'>{title}</strong> · {location}<br>"
                     f"<span dir='auto'>{excerpt}</span></li>")
    heading = "מקורות" if direction == "rtl" else "Sources"
    return (f"<section class='answer-sources' dir='{direction}'><strong>{heading}</strong>"
            f"<ol dir='{direction}'>{''.join(lines)}</ol></section>")


def _chat_messages(transcript: list[dict]) -> list[dict]:
    messages = []
    for turn in transcript:
        content = ("<div class='chat-text chat-loading' dir='auto' "
                   "role='status' aria-live='polite'>...</div>"
                   if turn.get("pending") else _message_text(turn["content"]))
        if turn["role"] == "assistant" and turn.get("citations"):
            content += _sources(turn["citations"], _text_direction(turn["content"]))
        messages.append({"role": turn["role"], "content": content})
    return messages


def render_state(raw: str) -> tuple[list[dict], str, str, str]:
    try:
        state = _state(raw)
    except (ValueError, TypeError):
        state = deepcopy(DEFAULT_STATE)
        return (_chat_messages(state["transcript"]),
                json.dumps(state, ensure_ascii=False), "", "Browser state was reset.")
    return (_chat_messages(state["transcript"]), json.dumps(state, ensure_ascii=False),
            _sources(state.get("citations", [])),
            "Q&A" if state.get("phase") == "qa" else "Collecting details")


def stage_turn(message: str, raw: str) -> tuple[list[dict], str, str, str]:
    """Show a local preview before the API call without advancing client history."""
    try:
        state = _state(raw)
    except (ValueError, TypeError):
        state = deepcopy(DEFAULT_STATE)
    clean = message.strip() if message else ""
    if not clean:
        return (_chat_messages(state["transcript"]),
                json.dumps(state, ensure_ascii=False), message, "")
    preview = state["transcript"] + [
        {"role": "user", "content": clean},
        {"role": "assistant", "content": "...", "pending": True},
    ]
    return (_chat_messages(preview), json.dumps(state, ensure_ascii=False), "", clean)


def send_turn(message: str, raw: str, client: httpx.Client | None = None
              ) -> tuple[list[dict], str, str, str, str]:
    try:
        state = _state(raw)
    except (ValueError, TypeError):
        state = deepcopy(DEFAULT_STATE)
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
                "Q&A" if updated["phase"] == "qa" else "Collecting details", "")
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
