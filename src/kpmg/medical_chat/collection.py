"""LLM-led collection and confirmation of a client-owned profile."""

from dataclasses import dataclass
import json

from .profile import profile_issues
from .telemetry import logger, request_id_var, trace_id, tracer


PROFILE_SCHEMA = {
    "type": "object", "properties": {
        "firstName": {"type": "string"}, "lastName": {"type": "string"},
        "idNumber": {"type": "string"}, "gender": {"type": "string"},
        "age": {"type": ["integer", "null"]},
        "hmoName": {"type": "string"}, "hmoCardNumber": {"type": "string"},
        "insuranceTier": {"type": "string"},
    },
    "required": ["firstName", "lastName", "idNumber", "gender", "age",
                 "hmoName", "hmoCardNumber", "insuranceTier"],
    "additionalProperties": False,
}
PROFILE_KEYS = tuple(PROFILE_SCHEMA["properties"])
COLLECTION_SCHEMA = {
    "type": "object", "properties": {
        "profile": PROFILE_SCHEMA,
        "reply": {"type": "string"},
        "ask_confirmation": {"type": "boolean"},
        "user_confirmed": {"type": "boolean"},
        "next_field": {"type": "string", "enum": ["", *PROFILE_KEYS]},
    },
    "required": ["profile", "reply", "ask_confirmation", "user_confirmed",
                 "next_field"],
    "additionalProperties": False,
}
CORRECTION_SCHEMA = {
    "type": "object", "properties": {"reply": {"type": "string"}},
    "required": ["reply"], "additionalProperties": False,
}


class CollectionError(ValueError):
    """Azure returned an unusable collection response."""


@dataclass(frozen=True)
class CollectionResult:
    phase: str
    reply: str
    profile: dict
    awaiting_confirmation: bool
    confirmed: bool


async def collect_turn(azure, message: str, profile: dict, history: list[dict],
                       awaiting_confirmation: bool,
                       deployment: str = "gpt-4o-mini") -> CollectionResult:
    issues = profile_issues(profile)
    system = (
        "You are collecting a user's details conversationally, in Hebrew or English. "
        "Collect firstName, lastName, 9-digit Israeli idNumber, gender, age 0-120, "
        "hmoName (מכבי/מאוחדת/כללית), 9-digit hmoCardNumber, and insuranceTier "
        "(זהב/כסף/ארד). Ask naturally for missing or incorrect details; choose the "
        "next question yourself, without a fixed question order. Normalize English "
        "HMO and tier names to Hebrew. Preserve existing values unless the user "
        "corrects them. The latest user message may be a short answer to the "
        "previous assistant question; extract that answer into the matching field. "
        "Never erase a known value unless the user explicitly corrects it. "
        "Never ask again for a filled field. Choose next_field only from fields "
        "that are still missing or invalid, or empty when all are valid. "
        "Never invent information. Use empty strings and null for "
        "unknown fields. When all details are present, summarize them and ask the "
        "user to confirm or correct them. Only set user_confirmed=true if the user "
        "explicitly confirms an earlier summary."
    )
    context = {"current_profile": profile, "validation_issues": issues,
               "awaiting_confirmation": awaiting_confirmation,
               "latest_message": message}
    messages = [{"role": "system", "content": system}]
    messages.extend(history[-16:])
    messages.append({"role": "user", "content": json.dumps(context, ensure_ascii=False)})
    with tracer.start_as_current_span("chat.collection", record_exception=False):
        response = await azure.chat.completions.create(
            model=deployment, messages=messages,
            response_format={"type": "json_schema", "json_schema": {
                "name": "collect_profile", "strict": True, "schema": COLLECTION_SCHEMA,
            }},
        )
    try:
        data = json.loads(response.choices[0].message.content or "")
        updated = data["profile"]
        reply = data["reply"].strip()
        if not isinstance(updated, dict) or not reply:
            raise CollectionError("Invalid collection response")
    except (KeyError, IndexError, TypeError, AttributeError,
            json.JSONDecodeError) as error:
        raise CollectionError("Invalid collection response") from error

    for key in PROFILE_KEYS:
        if updated.get(key) in ("", None) and profile.get(key) not in ("", None):
            updated[key] = profile[key]

    if history and history[-1]["role"] == "assistant" and \
            not awaiting_confirmation and not data["user_confirmed"]:
        with tracer.start_as_current_span("chat.collection_answer_repair", record_exception=False):
            repair = await azure.chat.completions.create(
                model=deployment,
                messages=[
                    {"role": "system", "content":
                     "Interpret the user's latest message as a possible answer to the "
                     "immediately preceding assistant question. Return the complete "
                     "profile with that answer applied when clear. Preserve known "
                     "values, and leave unknown fields empty or null. Do not guess."},
                    {"role": "user", "content": json.dumps({
                        "previous_question": history[-1]["content"],
                        "latest_answer": message, "current_profile": updated,
                    }, ensure_ascii=False)},
                ],
                response_format={"type": "json_schema", "json_schema": {
                    "name": "collection_answer_repair", "strict": True,
                    "schema": PROFILE_SCHEMA,
                }},
            )
        try:
            recovered = json.loads(repair.choices[0].message.content or "")
            if not isinstance(recovered, dict):
                raise CollectionError("Invalid answer repair response")
        except (KeyError, IndexError, TypeError, AttributeError,
                json.JSONDecodeError) as error:
            raise CollectionError("Invalid answer repair response") from error
        for key in PROFILE_KEYS:
            if updated.get(key) in ("", None) and recovered.get(key) not in ("", None):
                updated[key] = recovered[key]

    new_issues = profile_issues(updated)
    if new_issues and (data["ask_confirmation"] or data["user_confirmed"] or
                       data["next_field"] not in new_issues):
        with tracer.start_as_current_span("chat.collection_correction", record_exception=False):
            correction = await azure.chat.completions.create(
                model=deployment,
                messages=[
                    {"role": "system", "content":
                     "In the user's language, ask a short conversational question "
                     "for one of the listed invalid or missing fields. Choose the "
                     "next field yourself. Do not ask for a filled field, use a "
                     "form, or claim the profile is confirmed."},
                    {"role": "user", "content": json.dumps({
                        "latest_message": message, "profile": updated,
                        "validation_issues": new_issues,
                    }, ensure_ascii=False)},
                ],
                response_format={"type": "json_schema", "json_schema": {
                    "name": "collection_correction", "strict": True,
                    "schema": CORRECTION_SCHEMA,
                }},
            )
        try:
            reply = json.loads(correction.choices[0].message.content or "")["reply"].strip()
            if not reply:
                raise CollectionError("Empty correction response")
        except (KeyError, IndexError, TypeError, AttributeError,
                json.JSONDecodeError) as error:
            raise CollectionError("Invalid correction response") from error
    changed_after_review = bool(awaiting_confirmation and updated != profile)
    needs_fresh_summary = bool(not new_issues and not awaiting_confirmation and
                               not data["ask_confirmation"])
    if (changed_after_review or needs_fresh_summary) and not new_issues:
        with tracer.start_as_current_span("chat.collection_resummary", record_exception=False):
            resummary = await azure.chat.completions.create(
                model=deployment,
                messages=[
                    {"role": "system", "content":
                     "All required profile fields are now valid. Summarize every "
                     "updated detail in the user's language and ask for a fresh "
                     "confirmation. Do not claim confirmation yet."},
                    {"role": "user", "content": json.dumps(updated, ensure_ascii=False)},
                ],
                response_format={"type": "json_schema", "json_schema": {
                    "name": "collection_resummary", "strict": True,
                    "schema": CORRECTION_SCHEMA,
                }},
            )
        try:
            reply = json.loads(resummary.choices[0].message.content or "")["reply"].strip()
            if not reply:
                raise CollectionError("Empty confirmation summary")
        except (KeyError, IndexError, TypeError, AttributeError,
                json.JSONDecodeError) as error:
            raise CollectionError("Invalid confirmation summary") from error
    confirmed = bool(awaiting_confirmation and not changed_after_review and
                     not new_issues and data["user_confirmed"])
    awaiting = bool(not confirmed and not new_issues and
                    (changed_after_review or needs_fresh_summary or
                     data["ask_confirmation"]))
    logger.info("collection_complete", extra={
        "event": "collection_complete", "phase": "collect",
        "request_id": request_id_var.get(), "trace_id": trace_id(),
        "missing_fields": new_issues,
    })
    return CollectionResult("qa" if confirmed else "collect", reply, updated,
                            awaiting, confirmed)
