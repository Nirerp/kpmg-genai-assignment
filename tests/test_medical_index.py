import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import unittest
from pathlib import Path

from kpmg.medical_chat.index import build_index, open_index


SOURCE = Path(__file__).resolve().parents[1] / "data/phase_2"


def fake_embed(texts: list[str]) -> list[list[float]]:
    return [[float(len(text) % 7)] + [0.0] * 1535 for text in texts]


class MedicalIndexTests(unittest.TestCase):
    def test_builds_complete_readable_index(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "index.sqlite"
            build_index(SOURCE, target, fake_embed, "text-embedding-ada-002")
            with closing(open_index(SOURCE, target, "text-embedding-ada-002")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0], 342)
                self.assertEqual(db.execute("SELECT count(*) FROM records_fts").fetchone()[0], 342)
                row = db.execute("SELECT benefit, length(vector) FROM records WHERE source_id=?",
                                 ("alternative_services:r1:maccabi:gold",)).fetchone()
                self.assertEqual(row, ("70% הנחה, עד 20 טיפולים בשנה", 6144))

    def test_rejects_stale_source_and_wrong_deployment(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            source.mkdir()
            (source / "one.html").write_bytes((SOURCE / "alternative_services.html").read_bytes())
            target = Path(directory) / "index.sqlite"
            build_index(source, target, fake_embed, "text-embedding-ada-002")
            with self.assertRaisesRegex(ValueError, "deployment"):
                open_index(source, target, "other-deployment")
            (source / "one.html").write_text((source / "one.html").read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "stale"):
                open_index(source, target, "text-embedding-ada-002")

    def test_bad_embedding_batch_never_replaces_previous_index(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "index.sqlite"
            build_index(SOURCE, target, fake_embed, "text-embedding-ada-002")
            def bad_embed(texts: list[str]) -> list[list[float]]:
                return [[1.0] for _ in texts]
            with self.assertRaisesRegex(ValueError, "1536"):
                build_index(SOURCE, target, bad_embed, "text-embedding-ada-002")
            with closing(open_index(SOURCE, target, "text-embedding-ada-002")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0], 342)

    def test_concurrent_builds_do_not_share_a_temporary_database(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "index.sqlite"
            rendezvous = Barrier(2)

            def build() -> int:
                first = True

                def embed(texts: list[str]) -> list[list[float]]:
                    nonlocal first
                    if first:
                        first = False
                        rendezvous.wait(timeout=5)
                    return fake_embed(texts)

                return build_index(SOURCE, target, embed, "text-embedding-ada-002")

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: build(), range(2)))
            self.assertEqual(results, [342, 342])
            with closing(open_index(SOURCE, target, "text-embedding-ada-002")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0], 342)


if __name__ == "__main__":
    unittest.main()
