import asyncio
import json
from types import SimpleNamespace
import unittest

from fastapi.testclient import TestClient

from kpmg.medical_chat import api
from kpmg.medical_chat.collection import collect_turn


PROFILE = {"firstName": "Alice", "lastName": "Sample", "idNumber": "123456782",
           "gender": "female", "age": 35, "hmoName": "מכבי",
           "hmoCardNumber": "123456789", "insuranceTier": "זהב"}


class FakeCompletions:
    def __init__(self, profile=PROFILE, ask_confirmation=True, user_confirmed=False,
                 reply="Please confirm these details.", next_field="", repaired_profile=None):
        self.profile = profile
        self.ask_confirmation = ask_confirmation
        self.user_confirmed = user_confirmed
        self.reply = reply
        self.next_field = next_field
        self.repaired_profile = repaired_profile or profile
        self.correction_called = False
        self.repair_called = False

    async def create(self, **kwargs):
        schema = kwargs["response_format"]["json_schema"]["name"]
        if schema in ("collection_correction", "collection_resummary"):
            self.correction_called = True
            if schema == "collection_resummary":
                payload = {"reply": "Please confirm these details."}
            else:
                issues = json.loads(kwargs["messages"][1]["content"])["validation_issues"]
                payload = {"reply": "Please correct your age." if "age" in issues
                           else "What is your ID number?"}
        elif schema == "collection_answer_repair":
            self.repair_called = True
            payload = self.repaired_profile
        else:
            payload = {"profile": self.profile, "reply": self.reply,
                       "ask_confirmation": self.ask_confirmation,
                       "user_confirmed": self.user_confirmed,
                       "next_field": self.next_field}
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=json.dumps(payload)))],
            usage=SimpleNamespace(prompt_tokens=60, completion_tokens=25))


class MedicalCollectionTests(unittest.TestCase):
    def test_complete_profile_still_needs_a_separate_confirmation_turn(self):
        completions = FakeCompletions(user_confirmed=True)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "Here are my details", {}, [], False))
        self.assertEqual(result.phase, "collect")
        self.assertTrue(result.awaiting_confirmation)
        self.assertFalse(result.confirmed)
        self.assertEqual(result.profile, PROFILE)

        confirmed = asyncio.run(collect_turn(azure, "Yes, I confirm", PROFILE, [], True))
        self.assertEqual(confirmed.phase, "qa")
        self.assertTrue(confirmed.confirmed)

    def test_correction_to_reviewed_profile_requires_new_confirmation(self):
        completions = FakeCompletions(profile={**PROFILE, "age": 36},
                                      user_confirmed=True)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "Yes, but I am 36", PROFILE, [], True))
        self.assertEqual(result.phase, "collect")
        self.assertFalse(result.confirmed)
        self.assertTrue(result.awaiting_confirmation)

    def test_invalid_new_field_triggers_llm_correction_without_confirming(self):
        completions = FakeCompletions(profile={**PROFILE, "age": 121})
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "My age is 121", {}, [], False))
        self.assertFalse(result.awaiting_confirmation)
        self.assertFalse(result.confirmed)
        self.assertTrue(completions.correction_called)
        self.assertEqual(result.reply, "Please correct your age.")

    def test_incomplete_profile_keeps_llm_chosen_next_question(self):
        completions = FakeCompletions(profile={**PROFILE, "age": None},
                                      ask_confirmation=False,
                                      reply="How old are you?", next_field="age")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "My name is Alice", {}, [], False))
        self.assertEqual(result.reply, "How old are you?")
        self.assertFalse(completions.correction_called)

    def test_short_answer_to_previous_question_is_recovered(self):
        before = {**PROFILE, "lastName": "", "idNumber": ""}
        missed = {**before}
        recovered = {**before, "lastName": "פוטסמן"}
        completions = FakeCompletions(
            profile=missed, repaired_profile=recovered,
            reply="מה שם המשפחה שלך?", next_field="lastName", ask_confirmation=False)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "פוטסמן", before,
            [{"role": "user", "content": "ניר"},
             {"role": "assistant", "content": "מה שם המשפחה שלך?"}], False))
        self.assertTrue(completions.repair_called)
        self.assertEqual(result.profile["lastName"], "פוטסמן")
        self.assertNotIn("שם המשפחה", result.reply)

    def test_model_cannot_erase_known_surname_and_reask_it(self):
        before = {**PROFILE, "idNumber": ""}
        missed = {**before, "lastName": ""}
        completions = FakeCompletions(
            profile=missed, repaired_profile={**before, "lastName": "Invented"},
            reply="What is your last name?", next_field="lastName",
            ask_confirmation=False)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "Please continue", before,
            [{"role": "user", "content": "Sample"},
             {"role": "assistant", "content": "What is your ID?"}], False))
        self.assertEqual(result.profile["lastName"], "Sample")
        self.assertNotIn("last name", result.reply.lower())

    def test_repair_runs_when_another_field_also_progressed(self):
        before = {**PROFILE, "lastName": "", "idNumber": ""}
        partial = {**before, "idNumber": "123456782"}
        recovered = {**partial, "lastName": "ישראלי"}
        completions = FakeCompletions(
            profile=partial, repaired_profile=recovered,
            reply="מה שם המשפחה שלך?", next_field="lastName", ask_confirmation=False)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "ישראלי, ומספר הזהות 123456782", before,
            [{"role": "assistant", "content": "מה שם המשפחה שלך?"}], False))
        self.assertTrue(completions.repair_called)
        self.assertEqual(result.profile["lastName"], "ישראלי")

    def test_repaired_final_field_prompts_fresh_confirmation(self):
        before = {**PROFILE, "lastName": ""}
        completions = FakeCompletions(
            profile=before, repaired_profile={**PROFILE, "lastName": "Sample"},
            reply="What is your last name?", next_field="lastName",
            ask_confirmation=False)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "Sample", before,
            [{"role": "assistant", "content": "What is your last name?"}], False))
        self.assertEqual(result.profile["lastName"], "Sample")
        self.assertTrue(result.awaiting_confirmation)
        self.assertEqual(result.reply, "Please confirm these details.")

    def test_api_collection_returns_client_owned_state(self):
        completions = FakeCompletions()
        service = SimpleNamespace(_client=lambda: SimpleNamespace(
            chat=SimpleNamespace(completions=completions)))
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "Here are my details", "profile": {},
                "confirmed": False, "awaiting_confirmation": False, "history": [],
            })
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"], PROFILE)
        self.assertTrue(response.json()["awaiting_confirmation"])
        self.assertEqual(response.json()["citations"], [])

    def test_api_can_round_trip_unknown_age_as_null(self):
        completions = FakeCompletions(profile={**PROFILE, "age": None},
                                      ask_confirmation=False,
                                      reply="How old are you?")
        service = SimpleNamespace(_client=lambda: SimpleNamespace(
            chat=SimpleNamespace(completions=completions)))
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "My name is Alice", "profile": {},
                "history": [],
            })
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json()["profile"]["age"])
            followup = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "I am 35", "profile": response.json()["profile"],
                "history": [],
            })
            self.assertEqual(followup.status_code, 200)
        finally:
            api.app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
