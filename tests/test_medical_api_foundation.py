import json
import logging
import io
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from kpmg.medical_chat.api import app
from kpmg.medical_chat.telemetry import JsonFormatter, logger


class MedicalApiFoundationTests(unittest.TestCase):
    def test_api_has_health_and_request_correlation(self):
        client = TestClient(app)
        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

        response = client.post("/v1/medical-chat/turn", json={
            "phase": "qa", "message": "Hello", "profile": {},
            "confirmed": False, "history": [],
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(response.headers["x-request-id"]), 32)
        self.assertEqual(len(response.headers["x-trace-id"]), 32)

    def test_validation_rejects_empty_message_without_echoing_input(self):
        response = TestClient(app).post("/v1/medical-chat/turn", json={
            "phase": "qa", "message": "", "profile": {"idNumber": "123456789"},
            "confirmed": True, "history": [],
        })
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("123456789", response.text)
        self.assertIn("x-request-id", response.headers)

    def test_json_log_has_stable_fields_without_private_payload(self):
        record = logging.LogRecord("medical_chat", logging.ERROR, __file__, 1,
                                   "request_failed", (), None)
        record.event = "request_failed"
        record.request_id = "abc"
        record.trace_id = "def"
        record.error_type = "TimeoutError"
        record.reason = "Invalid number of claims"
        value = json.loads(JsonFormatter().format(record))
        self.assertEqual(value["level"], "ERROR")
        self.assertEqual(value["event"], "request_failed")
        self.assertEqual(value["service"], "medical-chat")
        self.assertEqual(value["request_id"], "abc")
        self.assertEqual(value["reason"], "Invalid number of claims")
        self.assertNotIn("history", value)

    def test_invalid_request_emits_structured_warning_without_payload(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        try:
            TestClient(app).post("/v1/medical-chat/turn", json={
                "phase": "qa", "message": "", "profile": {"idNumber": "123456789"},
            })
        finally:
            logger.removeHandler(handler)
        entries = [json.loads(line) for line in output.getvalue().splitlines()]
        invalid = next(entry for entry in entries if entry["event"] == "invalid_request")
        self.assertEqual(invalid["level"], "WARNING")
        self.assertNotIn("123456789", output.getvalue())

    def test_corrupt_index_reports_generic_unready_response(self):
        with patch("kpmg.medical_chat.api.open_index",
                   side_effect=sqlite3.DatabaseError("corrupt /private/index.sqlite")):
            response = TestClient(app).get("/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Knowledge index unavailable"})
        self.assertNotIn("/private", response.text)


if __name__ == "__main__":
    unittest.main()
