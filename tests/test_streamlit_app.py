import json
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from kpmg.ui.api_client import ExtractionError


APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


class StreamlitAppTests(unittest.TestCase):
    def test_upload_extracts_and_displays_direct_json(self):
        with patch("kpmg.ui.api_client.extract_document", return_value={"firstName": "דני", "signature": ""}):
            app = AppTest.from_file(str(APP)).run()
            app.file_uploader[0].set_value(("form.pdf", b"%PDF-1.7\nexample", "application/pdf")).run()
            app.button[0].click().run()

        self.assertFalse(app.exception)
        self.assertEqual(json.loads(app.json[0].value), {"firstName": "דני", "signature": ""})

    def test_new_upload_does_not_show_previous_result(self):
        with patch("kpmg.ui.api_client.extract_document", return_value={"firstName": "דני"}):
            app = AppTest.from_file(str(APP)).run()
            app.file_uploader[0].set_value(("first.pdf", b"%PDF-1.7\nfirst", "application/pdf")).run()
            app.button[0].click().run()
            self.assertEqual(len(app.json), 1)
            app.file_uploader[0].set_value(("second.pdf", b"%PDF-1.7\nsecond", "application/pdf")).run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.json), 0)

    def test_same_bytes_with_new_filename_clears_result(self):
        with patch("kpmg.ui.api_client.extract_document", return_value={"firstName": "דני"}):
            app = AppTest.from_file(str(APP)).run()
            app.file_uploader[0].set_value(("first.pdf", b"%PDF-1.7", "application/pdf")).run()
            app.button[0].click().run()
            app.file_uploader[0].set_value(("second.pdf", b"%PDF-1.7", "application/pdf")).run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.json), 0)
        self.assertNotIn("extraction_result", app.session_state)

    def test_removing_upload_clears_result_from_session(self):
        with patch("kpmg.ui.api_client.extract_document", return_value={"firstName": "דני"}):
            app = AppTest.from_file(str(APP)).run()
            app.file_uploader[0].set_value(("form.pdf", b"%PDF-1.7", "application/pdf")).run()
            app.button[0].click().run()
            app.file_uploader[0].set_value(None).run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.json), 0)
        self.assertNotIn("extraction_result", app.session_state)

    def test_api_failure_is_shown_without_result(self):
        with patch(
            "kpmg.ui.api_client.extract_document",
            side_effect=ExtractionError("Cannot connect. Start the extraction API and try again."),
        ):
            app = AppTest.from_file(str(APP)).run()
            app.file_uploader[0].set_value(("form.pdf", b"%PDF-1.7", "application/pdf")).run()
            app.button[0].click().run()

        self.assertFalse(app.exception)
        self.assertIn("Start the extraction API", app.error[0].value)
        self.assertEqual(len(app.json), 0)


if __name__ == "__main__":
    unittest.main()
