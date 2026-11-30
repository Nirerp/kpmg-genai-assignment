import unittest

import httpx

from kpmg.ui.api_client import ExtractionError, extract_document


class ExtractionClientTests(unittest.TestCase):
    def test_posts_file_and_returns_json_without_wrapper(self):
        def handle(request):
            self.assertEqual(request.url.path, "/v1/extractions")
            self.assertIn(b'name="file"; filename="form.pdf"', request.content)
            self.assertIn(b"%PDF-1.7", request.content)
            return httpx.Response(200, json={"firstName": "דני", "signature": ""})

        result = extract_document(
            "form.pdf", b"%PDF-1.7\nexample", base_url="http://localhost:8000",
            transport=httpx.MockTransport(handle),
        )
        self.assertEqual(result, {"firstName": "דני", "signature": ""})

    def test_unavailable_service_has_actionable_error(self):
        def handle(request):
            raise httpx.ConnectError("connection refused", request=request)

        with self.assertRaisesRegex(ExtractionError, "Start the extraction API"):
            extract_document(
                "form.pdf", b"%PDF-1.7", base_url="http://localhost:8000",
                transport=httpx.MockTransport(handle),
            )

    def test_invalid_upload_reports_file_problem(self):
        transport = httpx.MockTransport(
            lambda request: httpx.Response(400, json={"detail": "Invalid PDF"})
        )
        with self.assertRaisesRegex(ExtractionError, "Invalid PDF"):
            extract_document("form.pdf", b"bad", transport=transport)

    def test_oversize_upload_reports_limit(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(413))
        with self.assertRaisesRegex(ExtractionError, "20 MiB"):
            extract_document("form.pdf", b"%PDF-1.7", transport=transport)

    def test_oversized_ocr_text_does_not_claim_the_upload_is_20_mib(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(
            413, json={"detail": {"code": "document_too_complex", "message": "OCR evidence exceeds the supported limit"}},
        ))
        with self.assertRaisesRegex(ExtractionError, "too much text") as raised:
            extract_document("guide.pdf", b"%PDF-1.7", transport=transport)
        self.assertNotIn("20 MiB", str(raised.exception))

    def test_unrelated_pdf_gets_form_specific_feedback(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(
            422, json={"detail": {"code": "unsupported_form", "message": "Form 283 markers were not found"}},
        ))
        with self.assertRaisesRegex(ExtractionError, "Form 283"):
            extract_document("guide.pdf", b"%PDF-1.7", transport=transport)

    def test_server_failure_does_not_expose_internal_detail(self):
        transport = httpx.MockTransport(
            lambda request: httpx.Response(502, json={"detail": "secret internals"})
        )
        with self.assertRaises(ExtractionError) as raised:
            extract_document("form.pdf", b"%PDF-1.7", transport=transport)
        self.assertNotIn("secret internals", str(raised.exception))

    def test_malformed_success_is_rejected(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(200, text="no json"))
        with self.assertRaisesRegex(ExtractionError, "invalid response"):
            extract_document("form.pdf", b"%PDF-1.7", transport=transport)


if __name__ == "__main__":
    unittest.main()
