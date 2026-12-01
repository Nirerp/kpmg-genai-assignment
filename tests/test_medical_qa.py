import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from fastapi.testclient import TestClient

from kpmg.medical_chat import api
from kpmg.medical_chat.index import build_index
from kpmg.medical_chat.qa import ChatService


SOURCE = Path(__file__).resolve().parents[1] / "data/phase_2"
EXPECTED = "alternative_services:r1:maccabi:gold"
PROFILE = {"firstName": "Alice", "lastName": "Sample", "idNumber": "123456782",
           "gender": "female", "age": 35, "hmoName": "מכבי",
           "hmoCardNumber": "123456789", "insuranceTier": "זהב"}


class FakeEmbeddings:
    async def create(self, **kwargs):
        vector = [0.0] * 1536 if "unknown" in kwargs["input"] else [1.0] + [0.0] * 1535
        return SimpleNamespace(data=[SimpleNamespace(embedding=vector)])


class FakeCompletions:
    def __init__(self, source_id=EXPECTED, text="70% discount, up to 20 visits yearly.",
                 quote="70% הנחה, עד 20 טיפולים בשנה", supported=True,
                 require_context=False, claims=None):
        self.source_id = source_id
        self.text = text
        self.quote = quote
        self.supported = supported
        self.require_context = require_context
        self.claims = claims
        self.called = False
        self.verification_calls = 0

    async def create(self, **kwargs):
        self.called = True
        if kwargs["response_format"]["json_schema"]["name"] == "claim_verification":
            self.verification_calls += 1
            items = json.loads(kwargs["messages"][1]["content"])
            has_context = all(item.get("service") == "דיקור סיני (אקופונקטורה)"
                              and item.get("hmo") == "מכבי" and item.get("tier") == "זהב"
                              for item in items)
            verdict = (self.supported[min(self.verification_calls - 1,
                                          len(self.supported) - 1)]
                       if isinstance(self.supported, list) else self.supported)
            content = json.dumps({"supported": verdict and
                                  (not self.require_context or has_context)})
        else:
            content = json.dumps({"claims": self.claims if self.claims is not None else
                                  [{"text": self.text,
                                    "source_ids": [self.source_id],
                                    "evidence_quote": self.quote}],
                                  "fallback": ""})
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=30),
        )


class MedicalQATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.target = Path(cls.directory.name) / "index.sqlite"
        build_index(SOURCE, cls.target,
                    lambda texts: [[1.0] + [0.0] * 1535 for _ in texts], "test")

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def request(self, completions, message="דיקור סיני"):
        azure = SimpleNamespace(embeddings=FakeEmbeddings(),
                                chat=SimpleNamespace(completions=completions))
        service = ChatService(azure, SOURCE, self.target, "test", "gpt-4o")
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            result = TestClient(api.app).post("/v1/medical-chat/turn", json={
                "phase": "qa", "message": message,
                "profile": PROFILE,
                "confirmed": True, "history": [],
            })
        finally:
            api.app.dependency_overrides.clear()
        return result

    def test_answer_cites_verified_source_without_repeating_excerpt(self):
        result = self.request(FakeCompletions())
        self.assertEqual(result.status_code, 200)
        body = result.json()
        self.assertIn("[1]", body["reply"])
        self.assertEqual(body["citations"][0]["source_id"], EXPECTED)
        self.assertEqual(body["citations"][0]["source_file"],
                         "alternative_services.html")
        self.assertEqual(body["citations"][0]["excerpt"],
                         "70% הנחה, עד 20 טיפולים בשנה")
        self.assertNotIn("70% הנחה, עד 20 טיפולים בשנה", body["reply"])
        self.assertEqual(body["request_id"], result.headers["x-request-id"])

    def test_broad_complementary_medicine_question_can_cite_six_services(self):
        benefits = [
            ("r1", "דיקור סיני", "70% הנחה, עד 20 טיפולים בשנה"),
            ("r2", "שיאצו", "65% הנחה, עד 15 טיפולים בשנה"),
            ("r3", "רפלקסולוגיה", "60% הנחה, עד 12 טיפולים בשנה"),
            ("r4", "נטורופתיה", "70% הנחה, עד 16 טיפולים בשנה"),
            ("r5", "הומאופתיה", "65% הנחה, עד 12 טיפולים בשנה"),
            ("r6", "כירופרקטיקה", "75% הנחה, עד 18 טיפולים בשנה"),
        ]
        claims = [{"text": f"{service}: {benefit}",
                   "source_ids": [f"alternative_services:{row}:maccabi:gold"],
                   "evidence_quote": benefit}
                  for row, service, benefit in benefits]
        result = self.request(FakeCompletions(claims=claims),
                              message="אילו הטבות יש לי ברפואה משלימה?")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(result.json()["citations"]), 6)
        self.assertIn("כירופרקטיקה", result.json()["reply"])

    def test_verifier_sees_service_hmo_and_tier_besides_benefit_quote(self):
        result = self.request(FakeCompletions(
            text="חברי מכבי זהב זכאים ל-70% הנחה על דיקור סיני, עד 20 טיפולים בשנה.",
            require_context=True))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["citations"][0]["source_id"], EXPECTED)

    def test_model_cannot_cite_unretrieved_source(self):
        result = self.request(FakeCompletions("other:source"))
        self.assertEqual(result.status_code, 502)
        self.assertNotIn("other:source", result.text)

    def test_claim_requires_exact_support_and_matching_amounts(self):
        self.assertEqual(self.request(FakeCompletions(quote="invented quote")).status_code,
                         502)
        self.assertEqual(self.request(FakeCompletions(text="90% discount yearly.")).status_code,
                         502)
        rejected = self.request(FakeCompletions(
            text="70% discount, with no annual limit.", supported=False))
        self.assertEqual(rejected.status_code, 200)
        self.assertNotIn("no annual limit", rejected.json()["reply"])
        self.assertIn("לא מצאתי מידע", rejected.json()["reply"])
        self.assertEqual(rejected.json()["citations"], [])

    def test_verifier_retry_can_recover_a_supported_claim(self):
        completions = FakeCompletions(
            text="חברי מכבי זהב זכאים ל-70% הנחה על דיקור סיני עד 20 טיפולים בשנה.",
            supported=[False, True])
        recovered = self.request(completions, message="מה ההטבות שיש לי בדיקור סיני?")
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(completions.verification_calls, 2)
        self.assertIn("[1]", recovered.json()["reply"])
        self.assertEqual(recovered.json()["citations"][0]["source_file"],
                         "alternative_services.html")

    def test_verifier_twice_false_does_not_show_source_as_answer(self):
        rejected = self.request(FakeCompletions(
            text="חברי מכבי זהב זכאים ל-70% הנחה על דיקור סיני עד 20 טיפולים בשנה.",
            supported=False), message="מה ההטבות שיש לי בדיקור סיני?")
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(rejected.json()["citations"], [])
        self.assertNotIn("70%", rejected.json()["reply"])

    def test_verifier_rejection_without_service_match_fails_closed(self):
        rejected = self.request(FakeCompletions(supported=False),
                                message="What acupuncture benefits do I have?")
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(rejected.json()["citations"], [])
        self.assertIn("could not find support", rejected.json()["reply"])

    def test_unrelated_questions_do_not_receive_acupuncture_fallback(self):
        for question in ("What dental benefits do I have?",
                         "What benefits do I have for a wheelchair?",
                         "אני רוצה לדעת על טיפולי שיניים, לא דיקור סיני. מה הזכאות שלי?"):
            with self.subTest(question=question):
                rejected = self.request(FakeCompletions(supported=False), message=question)
                self.assertEqual(rejected.status_code, 200)
                self.assertEqual(rejected.json()["citations"], [])
                self.assertNotIn("דיקור סיני", rejected.json()["reply"])

    def test_confirmed_profile_requires_all_valid_fields(self):
        incomplete = TestClient(api.app).post("/v1/medical-chat/turn", json={
            "phase": "qa", "message": "דיקור", "profile": {
                "hmoName": "מכבי", "insuranceTier": "זהב"},
            "confirmed": True, "history": [],
        })
        self.assertEqual(incomplete.status_code, 409)
        invalid_age = TestClient(api.app).post("/v1/medical-chat/turn", json={
            "phase": "qa", "message": "דיקור", "profile": {**PROFILE, "age": 121},
            "confirmed": True, "history": [],
        })
        self.assertEqual(invalid_age.status_code, 409)

    def test_unknown_question_does_not_invent_sources(self):
        completion = FakeCompletions()
        result = self.request(completion, message="zzzzzzzz unknown")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["citations"], [])
        self.assertFalse(completion.called)

    def test_unconfirmed_profile_cannot_enter_qa(self):
        result = TestClient(api.app).post("/v1/medical-chat/turn", json={
            "phase": "qa", "message": "דיקור", "profile": {},
            "confirmed": False, "history": [],
        })
        self.assertEqual(result.status_code, 409)

    def test_source_endpoint_returns_exact_indexed_excerpt(self):
        azure = SimpleNamespace(embeddings=FakeEmbeddings(),
                                chat=SimpleNamespace(completions=FakeCompletions()))
        service = ChatService(azure, SOURCE, self.target, "test", "gpt-4o")
        api.app.dependency_overrides[api.get_chat_service] = lambda: service
        try:
            result = TestClient(api.app).get(f"/v1/medical-chat/sources/{EXPECTED}")
        finally:
            api.app.dependency_overrides.clear()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["excerpt"], "70% הנחה, עד 20 טיפולים בשנה")

    def test_public_phone_answer_uses_cited_general_number_without_service_extension(self):
        completions = FakeCompletions(
            source_id="communication_clinic_services:contact:maccabi",
            text="Call 3555* for general customer service.",
            quote="מכבי: 3555*", supported=False)
        azure = SimpleNamespace(embeddings=FakeEmbeddings(),
                                chat=SimpleNamespace(completions=completions))
        service = ChatService(azure, SOURCE, self.target, "test", "gpt-4o")
        reply, citations = asyncio.run(service.answer_contact(
            "מה מספר הטלפון של מכבי?", "מכבי"))
        self.assertIn("3555*", reply)
        self.assertIn("[1]", reply)
        self.assertNotIn("שלוחה", reply)
        self.assertNotIn("optometry", reply)
        self.assertEqual(len(citations), 1)
        self.assertEqual(citations[0]["tier"], None)
        self.assertIn("3555*", citations[0]["excerpt"])


if __name__ == "__main__":
    unittest.main()
