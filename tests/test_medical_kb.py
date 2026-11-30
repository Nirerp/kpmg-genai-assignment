import unittest
from pathlib import Path

from kpmg.medical_chat.kb import load_records


ROOT = Path(__file__).resolve().parents[1]


class MedicalKnowledgeTests(unittest.TestCase):
    def test_all_benefits_and_contacts_have_stable_sources(self):
        records = load_records(ROOT / "data/phase_2")
        self.assertEqual(len(records), 342)
        self.assertEqual(len({record.source_id for record in records}), 342)
        self.assertEqual(sum(record.kind == "benefit" for record in records), 324)
        self.assertEqual(sum(record.kind == "contact" for record in records), 18)

        example = next(record for record in records if record.source_id ==
                       "alternative_services:r1:maccabi:gold")
        self.assertEqual(example.service, "דיקור סיני (אקופונקטורה)")
        self.assertEqual(example.benefit, "70% הנחה, עד 20 טיפולים בשנה")
        self.assertEqual(example.source_file, "alternative_services.html")
        self.assertEqual(example.source_row, 1)
        self.assertIn("מכבי", example.embedding_text())

        contact = next(record for record in records if record.source_id ==
                       "alternative_services:contact:maccabi")
        self.assertIn("3555*", contact.benefit)
        self.assertEqual(contact.tier, None)
        self.assertIn("maccabi4u.co.il", contact.external_url)

    def test_missing_source_directory_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "No HTML files"):
            load_records(ROOT / "data/does_not_exist")


if __name__ == "__main__":
    unittest.main()
