import unittest
from unittest.mock import patch

from kpmg.form_extraction.fields import OUTPUT_TEMPLATE
from kpmg.form_extraction.pipeline import ExtractionPipeline, UnsupportedFormError


class FormIdentificationTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = object.__new__(ExtractionPipeline)
        self.pipeline.settings = {
            "DOCUMENTINTELLIGENCE_ENDPOINT": "https://example.invalid",
            "DOCUMENTINTELLIGENCE_API_KEY": "unused",
            "AZURE_OPENAI_DEPLOYMENT": "unused",
        }
        self.pipeline.client = object()

    def test_unrelated_ocr_is_rejected_before_azure_openai(self):
        with patch("kpmg.form_extraction.pipeline.analyze_upload", return_value={
            "content": "Celebrity interview guide. " * 6000,
            "pages": [],
        }), patch("kpmg.form_extraction.pipeline.extract_fields") as extract_fields:
            with self.assertRaises(UnsupportedFormError):
                self.pipeline.extract("guide.pdf", b"%PDF-1.7")
        extract_fields.assert_not_called()

    def test_form_283_ocr_reaches_field_extraction(self):
        with patch("kpmg.form_extraction.pipeline.analyze_upload", return_value={
            "content": "המוסד לביטוח לאומי\nתאריך הפגיעה\nשם משפחה\nחתימה",
            "pages": [],
        }), patch("kpmg.form_extraction.pipeline.extract_fields", return_value=OUTPUT_TEMPLATE) as extract_fields:
            result = self.pipeline.extract("283.pdf", b"%PDF-1.7")
        self.assertEqual(result, OUTPUT_TEMPLATE)
        extract_fields.assert_called_once()


if __name__ == "__main__":
    unittest.main()
