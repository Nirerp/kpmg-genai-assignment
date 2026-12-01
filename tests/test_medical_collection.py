import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from kpmg.medical_chat import api
from kpmg.medical_chat.collection import CollectionError, collect_turn


PROFILE = {"firstName": "Alice", "lastName": "Sample", "idNumber": "123456782",
           "gender": "female", "age": 35, "hmoName": "מכבי",
           "hmoCardNumber": "123456789", "insuranceTier": "זהב"}


class FakeCompletions:
    def __init__(self, profile=PROFILE, ask_confirmation=True, user_confirmed=False,
                 reply="Please confirm these details.", next_field="", repaired_profile=None,
                 public_contact_question="", contact_hmo="", service_question=False,
                 review_approved=False, polished_reply="אנא אשרי אם הפרטים נכונים."):
        self.review_approved = review_approved
        self.profile = profile
        self.ask_confirmation = ask_confirmation
        self.user_confirmed = user_confirmed
        self.reply = reply
        self.next_field = next_field
        self.repaired_profile = repaired_profile or profile
        self.public_contact_question = public_contact_question
        self.contact_hmo = contact_hmo
        self.service_question = service_question
        self.polished_reply = polished_reply
        self.polish_called = False
        self.correction_called = False
        self.repair_called = False
        self.models = []

    async def create(self, **kwargs):
        self.models.append(kwargs["model"])
        schema = kwargs["response_format"]["json_schema"]["name"]
        if schema == "profile_confirmation":
            payload = {"approved": self.review_approved, "reply": (
                "How can I help?" if self.review_approved else "אפשר לאשר או לתקן את הפרטים?")}
        elif schema == "collection_reply_polish":
            self.polish_called = True
            payload = {"reply": self.polished_reply}
        elif schema == "collection_contact_followup":
            context = json.loads(kwargs["messages"][1]["content"])
            payload = {"reply": "Please confirm all profile details." if not
                       context["missing_fields"] else "מה השם שלך?"}
        elif schema in ("collection_correction", "collection_resummary"):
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
                       "next_field": self.next_field,
                       "public_contact_question": self.public_contact_question,
                       "contact_hmo": self.contact_hmo,
                       "service_question": self.service_question}
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=json.dumps(payload)))],
            usage=SimpleNamespace(prompt_tokens=60, completion_tokens=25))


class MedicalCollectionTests(unittest.TestCase):
    def test_collection_api_uses_configured_mini_deployment(self):
        completions = FakeCompletions()
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        service = SimpleNamespace(_client=lambda: azure)
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            with patch.dict("os.environ", {"AZURE_OPENAI_COLLECTION_DEPLOYMENT": "mini-custom"}):
                response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                    "phase": "collect", "message": "My name is Alice Sample",
                    "profile": {}, "confirmed": False, "history": [],
                })
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(completions.models[0], "mini-custom")

    def test_hebrew_reply_repairs_foreign_word_and_false_storage_claim(self):
        completions = FakeCompletions(
            reply="פרטי הפרופיל שלך אופסנו בהצלחה. אנא bestätigen אם הפרטים נכונים.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "שמי דנה לוי", {}, [], False))
        self.assertTrue(completions.polish_called)
        self.assertEqual(result.reply, "אנא אשרי אם הפרטים נכונים.")

    def test_normal_hebrew_reply_needs_no_extra_model_call(self):
        completions = FakeCompletions(reply="אנא אשרי אם הפרטים נכונים.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "שמי דנה לוי", {}, [], False))
        self.assertEqual(result.reply, "אנא אשרי אם הפרטים נכונים.")
        self.assertFalse(completions.polish_called)

    def test_rewrite_must_preserve_visible_profile_values(self):
        completions = FakeCompletions(
            profile={**PROFILE, "firstName": "דנה", "lastName": "לוי"},
            reply="דנה לוי, 123456782. אנא bestätigen שהפרטים נכונים.",
            polished_reply="אנא אשרי שהפרטים נכונים.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with self.assertRaises(CollectionError):
            asyncio.run(collect_turn(azure, "שמי דנה לוי", {}, [], False))

    def test_rewrite_must_preserve_confirmation_request(self):
        completions = FakeCompletions(
            reply="אנא bestätigen אם הפרטים נכונים.",
            polished_reply="הבנתי.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with self.assertRaises(CollectionError):
            asyncio.run(collect_turn(azure, "שמי דנה לוי", {}, [], False))

    def test_hebrew_storage_claim_variants_trigger_repair(self):
        for claim in ("שמרתי את הפרטים שלך", "הפרטים אוחסנו במערכת", "הפרט נשמר"):
            with self.subTest(claim=claim):
                completions = FakeCompletions(reply=claim + ". אנא אשרי אם הפרטים נכונים.")
                azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
                result = asyncio.run(collect_turn(azure, "שמי דנה לוי", {}, [], False))
                self.assertTrue(completions.polish_called)
                self.assertNotIn(claim, result.reply)

    def test_truthful_negative_storage_statement_needs_no_repair(self):
        for message, reply in (
            ("שמי דנה", "הפרטים לא נשמרו בשרת. אנא אשרי אם הפרטים נכונים."),
            ("שמי דנה", "לא שמרתי את הפרטים שלך. אנא אשרי אם הפרטים נכונים."),
            ("My name is Dina", "Your details were not saved on a server. Please confirm."),
            ("My name is Dina", "I haven't saved your details. Please confirm."),
            ("My name is Dina", "Your details weren't saved. Please confirm."),
            ("My name is Dina", "Your details aren't stored. Please confirm."),
        ):
            with self.subTest(reply=reply):
                completions = FakeCompletions(reply=reply)
                azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
                result = asyncio.run(collect_turn(azure, message, {}, [], False))
                self.assertEqual(result.reply, reply)
                self.assertFalse(completions.polish_called)

    def test_positive_storage_claim_after_negated_sentence_is_repaired(self):
        for message, reply in (
            ("שמי דנה", "לא שמרתי קודם. עכשיו שמרתי את הפרטים שלך. אנא אשרי אם הם נכונים."),
            ("שמי דנה", "לא שמרתי קודם אבל עכשיו שמרתי את הפרטים שלך. אנא אשרי אם הם נכונים."),
            ("שמי דנה", "לא שמרתי קודם ועכשיו שמרתי את הפרטים שלך. אנא אשרי אם הם נכונים."),
            ("My name is Dina", "I did not save before but I saved them now. Please confirm."),
            ("My name is Dina", "I did not save before and now I saved your details. Please confirm."),
        ):
            with self.subTest(reply=reply):
                completions = FakeCompletions(
                    reply=reply,
                    review_approved=False, polished_reply=("Please confirm the details." if message.startswith("My")
                                    else "אנא אשרי אם הפרטים נכונים."))
                azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
                result = asyncio.run(collect_turn(azure, message, {}, [], False))
                self.assertTrue(completions.polish_called)
                self.assertEqual(result.reply, completions.polished_reply)

    def test_complete_profile_still_needs_a_separate_confirmation_turn(self):
        completions = FakeCompletions(user_confirmed=True, review_approved=True)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "Here are my details", {}, [], False))
        self.assertEqual(result.phase, "collect")
        self.assertTrue(result.awaiting_confirmation)
        self.assertFalse(result.confirmed)
        self.assertEqual(result.profile, PROFILE)

        confirmed = asyncio.run(collect_turn(azure, "Yes, I confirm", PROFILE, [], True))
        self.assertEqual(confirmed.phase, "qa")
        self.assertTrue(confirmed.confirmed)

    def test_benefit_question_cannot_confirm_profile_or_repeat_saved_claim(self):
        completions = FakeCompletions(
            profile=PROFILE, user_confirmed=True, ask_confirmation=False,
            service_question=True,
            reply="הפרטים שלך עודכנו בהצלחה. אנא אשרי את הפרטים.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "לא, מה ההטבות שיש לי בדיקור סיני?", PROFILE,
            [{"role": "assistant", "content": "האם הפרטים נכונים?"}], True))
        self.assertEqual(result.phase, "collect")
        self.assertFalse(result.confirmed)
        self.assertTrue(result.awaiting_confirmation)
        self.assertIn("לאשר", result.reply)
        self.assertNotIn("עודכנו", result.reply)

    def test_benefit_question_stays_unconfirmed_even_if_model_misses_intent(self):
        completions = FakeCompletions(profile=PROFILE, user_confirmed=True,
                                      ask_confirmation=False, service_question=False,
                                      reply="הפרטים שלך עודכנו בהצלחה. אנא אשרי.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "מה ההטבות שמגיעות לי ברפואה משלימה?", PROFILE, [], True))
        self.assertEqual(result.phase, "collect")
        self.assertFalse(result.confirmed)
        self.assertTrue(result.awaiting_confirmation)
        self.assertNotIn("עודכנו", result.reply)

    def test_unpunctuated_benefit_question_does_not_repeat_saved_claim(self):
        completions = FakeCompletions(profile=PROFILE, user_confirmed=False,
                                      ask_confirmation=False, service_question=False,
                                      reply="הפרטים שלך עודכנו בהצלחה.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "ההטבות בדיקור סיני", PROFILE, [], True))
        self.assertTrue(result.awaiting_confirmation)
        self.assertNotIn("עודכנו", result.reply)

    def test_misclassified_contact_question_does_not_skip_confirmation_gate(self):
        completions = FakeCompletions(profile=PROFILE, user_confirmed=False,
                                      ask_confirmation=False, service_question=True,
                                      public_contact_question="טלפון מכבי", contact_hmo="מכבי",
                                      reply="הפרטים שלך עודכנו בהצלחה.")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(azure, "מה ההטבות בדיקור סיני?", PROFILE, [], True))
        self.assertEqual(result.public_contact_question, "")
        self.assertNotIn("עודכנו", result.reply)

    def test_conflicting_confirmation_verdicts_cannot_open_qa(self):
        completions = FakeCompletions(profile=PROFILE, user_confirmed=False, review_approved=True)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with self.assertRaises(CollectionError):
            asyncio.run(collect_turn(azure, "I confirm provided my tier is Silver", PROFILE, [], True))

    def test_common_explicit_confirmation_phrases(self):
        for message in ("כן, הכל נכון", "מאשר את הפרטים", "Every detail in that summary checks out"):
            with self.subTest(message=message):
                completions = FakeCompletions(profile=PROFILE, user_confirmed=True,
                                              ask_confirmation=False,
                                              reply="Your profile is confirmed.", review_approved=True)
                azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
                result = asyncio.run(collect_turn(azure, message, PROFILE, [], True))
                self.assertTrue(result.confirmed)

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

    def test_answer_repair_skips_prior_cited_contact_answer(self):
        before = {**PROFILE, "age": None, "idNumber": ""}
        after = {**before, "age": 35}
        completions = FakeCompletions(
            profile=after, repaired_profile=after,
            reply="What is your ID number?", next_field="idNumber",
            ask_confirmation=False)
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        asyncio.run(collect_turn(
            azure, "I am 35", before,
            [{"role": "assistant", "content": "מכבי: 3555* [1]"}], False))
        self.assertFalse(completions.repair_called)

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

    def test_public_contact_question_gets_cited_answer_during_collection(self):
        partial = {key: "" for key in PROFILE}
        partial["age"] = None
        partial["hmoName"] = "מכבי"
        completions = FakeCompletions(
            profile=partial, ask_confirmation=False, next_field="firstName",
            reply="מה השם שלך?", public_contact_question="מה מספר הטלפון של מכבי?",
            contact_hmo="מכבי")
        citation = {"source_id": "optometry_services:contact:maccabi",
                    "source_file": "optometry_services.html", "source_row": None,
                    "service": "פרטי קשר", "hmo": "מכבי", "tier": None,
                    "excerpt": "מכבי: 3555*"}
        service = SimpleNamespace(
            _client=lambda: SimpleNamespace(chat=SimpleNamespace(completions=completions)),
            answer_contact=AsyncMock(return_value=("3555* [1]", [citation])))
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "מה מספר הטלפון של מכבי?",
                "profile": {}, "history": [],
            })
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["phase"], "collect")
        self.assertFalse(response.json()["confirmed"])
        self.assertIn("3555* [1]", response.json()["reply"])
        self.assertIn("מה השם שלך?", response.json()["reply"])
        self.assertEqual(response.json()["citations"], [citation])
        self.assertEqual(service.answer_contact.await_args.args[1], "מכבי")

    def test_contact_answer_keeps_new_profile_confirmation_visible(self):
        completions = FakeCompletions(
            profile=PROFILE, ask_confirmation=True,
            reply="Please confirm all profile details.",
            public_contact_question="What is Maccabi's phone number?",
            contact_hmo="מכבי")
        service = SimpleNamespace(
            _client=lambda: SimpleNamespace(chat=SimpleNamespace(completions=completions)),
            answer_contact=AsyncMock(return_value=("Call 3555* [1]", [])))
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "My ID is 123456782. What's Maccabi's phone?",
                "profile": {}, "history": [],
            })
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["awaiting_confirmation"])
        self.assertIn("Call 3555* [1]", response.json()["reply"])
        self.assertIn("Please confirm all profile details.", response.json()["reply"])

    def test_generic_website_request_is_not_routed_to_service_specific_url(self):
        partial = {key: "" for key in PROFILE}
        partial["age"] = None
        completions = FakeCompletions(
            profile=partial, ask_confirmation=False, next_field="firstName",
            reply="What is your first name?",
            public_contact_question="What is Maccabi's website?", contact_hmo="מכבי")
        azure = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        result = asyncio.run(collect_turn(
            azure, "What is Maccabi's website?", {}, [], False))
        self.assertEqual(result.public_contact_question, "")

    def test_contact_answer_does_not_repeat_uncited_model_phone_claim(self):
        partial = {key: "" for key in PROFILE}
        partial["age"] = None
        partial["hmoName"] = "מכבי"
        completions = FakeCompletions(
            profile=partial, ask_confirmation=False, next_field="firstName",
            reply="Maccabi phone is 3555*, trust me.",
            public_contact_question="מה מספר הטלפון של מכבי?", contact_hmo="מכבי")
        service = SimpleNamespace(
            _client=lambda: SimpleNamespace(chat=SimpleNamespace(completions=completions)),
            answer_contact=AsyncMock(return_value=("מכבי: 3555* [1]", [])))
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            response = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "collect", "message": "מה מספר הטלפון של מכבי?",
                "profile": {}, "history": [],
            })
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("trust me", response.json()["reply"])
        self.assertIn("מה השם שלך?", response.json()["reply"])


if __name__ == "__main__":
    unittest.main()
