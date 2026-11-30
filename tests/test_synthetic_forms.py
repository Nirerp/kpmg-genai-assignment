import json
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from scripts.generate_english_forms import generate_all


class SyntheticFormTests(unittest.TestCase):
    def test_generator_uses_repository_blank_form_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            outputs = generate_all(destination=Path(directory))
            self.assertEqual({path.stem for path, _ in outputs}, {"english_full", "english_sparse"})
            self.assertTrue(all(len(PdfReader(path).pages) == 2 for path, _ in outputs))

    def test_generator_creates_two_distinct_two_page_forms_and_references(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "blank.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=612, height=792)
            writer.add_blank_page(width=612, height=792)
            with source.open("wb") as file:
                writer.write(file)
            outputs = generate_all(source, Path(directory))
            self.assertEqual(len(outputs), 2)
            self.assertEqual({path.stem for path, _ in outputs}, {"english_full", "english_sparse"})

            full_pdf, full_reference = outputs[0]
            sparse_pdf, sparse_reference = outputs[1]
            self.assertEqual(len(PdfReader(full_pdf).pages), 2)
            self.assertEqual(len(PdfReader(sparse_pdf).pages), 2)
            self.assertIn("ALICE", PdfReader(full_pdf).pages[0].extract_text())
            self.assertIn("BEN", PdfReader(sparse_pdf).pages[0].extract_text())

            full = json.loads(full_reference.read_text())
            sparse = json.loads(sparse_reference.read_text())
            self.assertEqual(full["firstName"], "ALICE")
            self.assertEqual(sparse["firstName"], "BEN")
            self.assertEqual(sparse["signature"], "")
            self.assertEqual(sparse["mobilePhone"], "")

    def test_generator_rejects_wrong_page_geometry(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "wrong-size.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=500, height=792)
            writer.add_blank_page(width=612, height=792)
            with source.open("wb") as file:
                writer.write(file)
            with self.assertRaisesRegex(ValueError, "page size or rotation"):
                generate_all(source, Path(directory) / "output")


if __name__ == "__main__":
    unittest.main()
