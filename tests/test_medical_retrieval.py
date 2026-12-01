from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from kpmg.medical_chat.index import build_index, open_index
from kpmg.medical_chat.retrieval import search


SOURCE = Path(__file__).resolve().parents[1] / "data/phase_2"


def topic_vector(text: str) -> list[float]:
    return [float("דיקור" in text), float("שיניים" in text)] + [0.0] * 1534


class MedicalRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.target = Path(cls.directory.name) / "index.sqlite"
        build_index(SOURCE, cls.target,
                    lambda texts: [topic_vector(text) for text in texts], "test")

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_hybrid_finds_exact_benefit_and_preserves_source(self):
        with closing(open_index(SOURCE, self.target, "test")) as db:
            hits = search(db, "דיקור סיני", "מכבי", "זהב", topic_vector("דיקור"))
        self.assertEqual(hits[0].record.source_id,
                         "alternative_services:r1:maccabi:gold")
        self.assertEqual(hits[0].record.benefit, "70% הנחה, עד 20 טיפולים בשנה")
        self.assertTrue(hits[0].lexical_rank or hits[0].vector_rank)

    def test_filter_is_applied_before_ranking_in_all_modes(self):
        with closing(open_index(SOURCE, self.target, "test")) as db:
            for mode in ("bm25", "vector", "hybrid"):
                hits = search(db, "דיקור סיני", "כללית", "כסף",
                              topic_vector("דיקור"), mode=mode)
                self.assertTrue(hits, mode)
                self.assertTrue(all(hit.record.hmo == "כללית" and
                                    hit.record.tier in ("כסף", None) for hit in hits))

    def test_invalid_scope_and_empty_query_are_rejected(self):
        with closing(open_index(SOURCE, self.target, "test")) as db:
            with self.assertRaises(ValueError):
                search(db, "דיקור", "other", "זהב", topic_vector("דיקור"))
            with self.assertRaises(ValueError):
                search(db, "  ", "מכבי", "זהב", topic_vector("דיקור"))

    def test_lexical_modes_work_without_an_embedding(self):
        with closing(open_index(SOURCE, self.target, "test")) as db:
            bm25 = search(db, "דיקור סיני", "מכבי", "זהב", None, mode="bm25")
            exact = search(db, "האם יש דיקור סיני (אקופונקטורה)?", "מכבי",
                           "זהב", None, mode="exact")
            short_name = search(db, "דיקור סיני", "מכבי", "זהב", None,
                                mode="exact")
        self.assertEqual(bm25[0].record.source_id,
                         "alternative_services:r1:maccabi:gold")
        self.assertEqual(exact[0].record.source_id,
                         "alternative_services:r1:maccabi:gold")
        self.assertEqual(short_name[0].record.source_id,
                         "alternative_services:r1:maccabi:gold")

    def test_contact_search_needs_no_membership_tier(self):
        with closing(open_index(SOURCE, self.target, "test")) as db:
            hits = search(db, "טלפון מכבי", "מכבי", None, None, mode="bm25")
        self.assertTrue(hits)
        self.assertTrue(all(hit.record.kind == "contact" and
                            hit.record.hmo == "מכבי" and
                            hit.record.tier is None for hit in hits))
        self.assertIn("3555", hits[0].record.benefit)


if __name__ == "__main__":
    unittest.main()
