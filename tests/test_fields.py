import importlib
import importlib.util
import unittest


def part1_module():
    if importlib.util.find_spec("kpmg.form_extraction.fields") is None:
        return None
    return importlib.import_module("kpmg.form_extraction.fields")


class OutputContractTests(unittest.TestCase):
    def test_missing_nested_fields_become_empty_and_extra_fields_disappear(self):
        # Catches leaking model-added keys or leaving required fields absent.
        part1 = part1_module()
        self.assertIsNotNone(part1)
        template = {
            "firstName": "",
            "dateOfBirth": {"day": "", "month": "", "year": ""},
            "mobilePhone": "",
        }
        model_output = {
            "firstName": "דני",
            "dateOfBirth": {"day": "02", "year": None},
            "extra": "should not appear",
        }

        self.assertEqual(
            part1.normalize_output(model_output, template),
            {
                "firstName": "דני",
                "dateOfBirth": {"day": "02", "month": "", "year": ""},
                "mobilePhone": "",
            },
        )

    def test_comparison_reports_only_wrong_leaf_paths(self):
        # Catches a comparator that misses nested dates or reports correct fields.
        part1 = part1_module()
        self.assertIsNotNone(part1)
        reference = {
            "firstName": "דני",
            "dateOfBirth": {"day": "02", "month": "03"},
            "mobilePhone": "0501234567",
        }
        extracted = {
            "firstName": "דני",
            "dateOfBirth": {"day": "2", "month": "03"},
            "mobilePhone": "6501234567",
        }

        self.assertEqual(
            part1.compare_fields(extracted, reference),
            ["/dateOfBirth/day", "/mobilePhone"],
        )

    def test_validation_separates_contract_completeness_and_reviewed_accuracy(self):
        part1 = part1_module()
        self.assertIsNotNone(part1)
        template = {"firstName": "", "dateOfBirth": {"day": "", "month": ""}}
        output = {"firstName": "דני", "dateOfBirth": {"day": "02", "month": ""}}
        reference = {"firstName": "דני", "dateOfBirth": {"day": "03", "month": ""}}

        report = part1.validate_output(output, template, reference)
        self.assertTrue(report["schemaValid"])
        self.assertEqual(report["filledFields"], 2)
        self.assertEqual(report["totalFields"], 3)
        self.assertEqual(report["referenceMismatches"], ["/dateOfBirth/day"])

        incomplete = {"firstName": "דני", "dateOfBirth": {"day": 2}}
        self.assertFalse(part1.validate_output(incomplete, template)["schemaValid"])

    def test_upload_rejects_non_document_or_empty_content(self):
        from kpmg.form_extraction.ocr import validate_upload

        self.assertEqual(validate_upload("form.PDF", b"%PDF-1.7\nexample"), "pdf")
        self.assertEqual(validate_upload("form.jpeg", b"\xff\xd8\xffexample"), "jpeg")
        with self.assertRaises(ValueError):
            validate_upload("form.txt", b"hello")
        with self.assertRaises(ValueError):
            validate_upload("form.pdf", b"")

    def test_id_checksum_is_a_warning_without_changing_extracted_digits(self):
        part1 = part1_module()
        template = {"idNumber": ""}
        valid = part1.validate_output({"idNumber": "123456782"}, template)
        self.assertEqual(valid["fieldWarnings"], [])

        invalid = part1.validate_output({"idNumber": "877524563"}, template)
        self.assertTrue(invalid["schemaValid"])
        self.assertEqual(invalid["fieldWarnings"], ["/idNumber: checksum does not match"])

        too_long = part1.validate_output({"idNumber": "8775245631"}, template)
        self.assertEqual(too_long["fieldWarnings"], ["/idNumber: expected 9 digits"])

    def test_suspicious_mobile_is_flagged_without_guessing_a_replacement(self):
        part1 = part1_module()
        template = {"mobilePhone": ""}
        report = part1.validate_output({"mobilePhone": "6502474947"}, template)
        self.assertTrue(report["schemaValid"])
        self.assertEqual(report["fieldWarnings"], ["/mobilePhone: expected a 10-digit Israeli mobile number beginning 05"])
        self.assertEqual(part1.validate_output({"mobilePhone": "0502474947"}, template)["fieldWarnings"], [])

    def test_layout_without_optional_dimensions_is_still_usable(self):
        # Catches a valid Azure page response causing a KeyError before extraction.
        part1 = part1_module()
        ocr = {"content": "hello", "pages": [{"pageNumber": 1, "lines": []}]}
        self.assertEqual(part1.compact_layout(ocr)["pages"][0]["page"], 1)

    def test_selected_checkbox_uses_nearest_label_on_its_left(self):
        # Catches choosing the adjacent option on the right in the RTL template.
        part1 = part1_module()
        ocr = {"pages": [{
            "pageNumber": 1,
            "lines": [
                {"content": "נקבה", "polygon": [5.96, 3.98, 6.26, 3.98, 6.26, 4.06, 5.96, 4.06]},
                {"content": "זכר", "polygon": [6.74, 3.98, 6.94, 3.98, 6.94, 4.06, 6.74, 4.06]},
            ],
            "selectionMarks": [{
                "state": "selected", "polygon": [6.34, 3.94, 6.44, 3.94, 6.44, 4.02, 6.34, 4.02],
            }],
        }]}
        self.assertEqual(part1.compact_layout(ocr)["pages"][0]["selectedLabels"], ["נקבה"])

    def test_excessive_ocr_evidence_is_rejected_before_model_call(self):
        # Catches sending an unbounded OCR response to Azure OpenAI.
        part1 = part1_module()
        ocr = {"content": "x" * 1_000_000, "pages": []}
        with self.assertRaises(ValueError):
            part1.extract_fields(ocr, {}, object(), "gpt-4o")


if __name__ == "__main__":
    unittest.main()
