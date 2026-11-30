import importlib
import unittest

from fastapi.testclient import TestClient


def api_module():
    try:
        return importlib.import_module("kpmg.form_extraction.api")
    except ModuleNotFoundError:
        return None


class ExtractionApiTests(unittest.TestCase):
    def test_upload_returns_fields_directly_without_a_response_wrapper(self):
        # Catches an API response that nests the assignment JSON under another key.
        api = api_module()
        self.assertIsNotNone(api)

        class Extractor:
            def extract(self, filename, contents):
                return {"firstName": "דני", "signature": ""}

        api.app.dependency_overrides[api.get_extractor] = lambda: Extractor()
        try:
            response = TestClient(api.app).post(
                "/v1/extractions",
                files={"file": ("form.pdf", b"%PDF-1.7\nexample", "application/pdf")},
            )
        finally:
            api.app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"firstName": "דני", "signature": ""})

    def test_invalid_upload_is_rejected_before_azure_calls(self):
        # Catches accidental processing of an unsupported or mislabeled file.
        api = api_module()
        self.assertIsNotNone(api)

        class Extractor:
            def extract(self, filename, contents):
                raise AssertionError("Azure pipeline should not run")

        api.app.dependency_overrides[api.get_extractor] = lambda: Extractor()
        try:
            response = TestClient(api.app).post(
                "/v1/extractions",
                files={"file": ("form.pdf", b"not a PDF", "application/pdf")},
            )
        finally:
            api.app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 400)

    def test_health_works_without_azure_configuration(self):
        # Catches a health route that initializes paid external clients.
        api = api_module()
        self.assertIsNotNone(api)
        response = TestClient(api.app).get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_oversized_ocr_evidence_returns_client_error(self):
        # Catches a bounded-document failure being reported as an Azure outage.
        api = api_module()
        self.assertIsNotNone(api)
        from kpmg.form_extraction.fields import EvidenceTooLargeError

        class Extractor:
            def extract(self, filename, contents):
                raise EvidenceTooLargeError("OCR evidence exceeds the supported limit")

        api.app.dependency_overrides[api.get_extractor] = lambda: Extractor()
        try:
            response = TestClient(api.app).post(
                "/v1/extractions",
                files={"file": ("form.pdf", b"%PDF-1.7\nexample", "application/pdf")},
            )
        finally:
            api.app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["detail"]["code"], "document_too_complex")

    def test_unrelated_pdf_reports_unsupported_form(self):
        # A valid PDF with unrelated content must not be reported as an oversized upload.
        api = api_module()
        from kpmg.form_extraction.pipeline import UnsupportedFormError

        class Extractor:
            def extract(self, filename, contents):
                raise UnsupportedFormError("Form 283 markers were not found")

        api.app.dependency_overrides[api.get_extractor] = lambda: Extractor()
        try:
            response = TestClient(api.app).post(
                "/v1/extractions",
                files={"file": ("guide.pdf", b"%PDF-1.7\nnot a form", "application/pdf")},
            )
        finally:
            api.app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["code"], "unsupported_form")


if __name__ == "__main__":
    unittest.main()
