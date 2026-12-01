"""Offline SQLite knowledge index with ADA 002 vectors and FTS5 text."""

from array import array
from collections.abc import Callable
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import tempfile

from .kb import load_records


EMBEDDING_DIMENSION = 1536
EmbedBatch = Callable[[list[str]], list[list[float]]]


def index_path(root: Path) -> Path:
    """Resolve a relative CHAT_INDEX_PATH from the project root for every consumer."""
    return root / os.getenv("CHAT_INDEX_PATH", ".run/chat-index.sqlite")


def source_digest(source_dir: Path) -> str:
    paths = sorted(source_dir.glob("*.html"))
    if not paths:
        raise ValueError(f"No HTML files in {source_dir}")
    digest = sha256()
    for path in paths:
        digest.update(path.name.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def build_index(source_dir: Path, target: Path, embed_batch: EmbedBatch,
                deployment: str) -> int:
    """Build into a temporary database, then replace the previous index atomically."""
    records = load_records(source_dir)
    digest = source_digest(source_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp",
                                         dir=target.parent)
    os.close(descriptor)
    temporary = Path(name)
    db = sqlite3.connect(temporary)
    try:
        db.executescript("""
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE records (
                source_id TEXT PRIMARY KEY, source_file TEXT NOT NULL,
                source_row INTEGER, category TEXT NOT NULL, service TEXT NOT NULL,
                hmo TEXT NOT NULL, tier TEXT, benefit TEXT NOT NULL,
                kind TEXT NOT NULL, external_url TEXT NOT NULL,
                embedding_text TEXT NOT NULL, vector BLOB NOT NULL
            );
            CREATE VIRTUAL TABLE records_fts USING fts5(
                source_id UNINDEXED, text, tokenize='unicode61'
            );
            CREATE INDEX records_scope ON records(hmo, tier);
        """)
        db.executemany("INSERT INTO metadata VALUES (?, ?)", [
            ("source_digest", digest), ("deployment", deployment),
            ("dimension", str(EMBEDDING_DIMENSION)),
        ])
        for start in range(0, len(records), 32):
            batch = records[start:start + 32]
            vectors = embed_batch([record.embedding_text() for record in batch])
            if len(vectors) != len(batch) or any(len(v) != EMBEDDING_DIMENSION for v in vectors):
                raise ValueError("Expected one 1536-dimensional embedding per record")
            for record, vector in zip(batch, vectors, strict=True):
                db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    record.source_id, record.source_file, record.source_row,
                    record.category, record.service, record.hmo, record.tier,
                    record.benefit, record.kind, record.external_url,
                    record.embedding_text(), array("f", vector).tobytes(),
                ))
                db.execute("INSERT INTO records_fts(source_id, text) VALUES (?, ?)",
                           (record.source_id, record.embedding_text()))
        db.commit()
        db.close()
        os.chmod(temporary, 0o600)
        temporary.replace(target)
    except BaseException:
        db.close()
        temporary.unlink(missing_ok=True)
        raise
    return len(records)


def open_index(source_dir: Path, target: Path, deployment: str) -> sqlite3.Connection:
    if not target.is_file():
        raise ValueError(f"Knowledge index missing: run make chat-index ({target})")
    db = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    try:
        metadata = dict(db.execute("SELECT key, value FROM metadata"))
        if metadata.get("source_digest") != source_digest(source_dir):
            raise ValueError("Knowledge index is stale: run make chat-index")
        if metadata.get("deployment") != deployment:
            raise ValueError("Knowledge index deployment differs: run make chat-index")
        if metadata.get("dimension") != str(EMBEDDING_DIMENSION):
            raise ValueError("Knowledge index vector dimension differs")
        return db
    except BaseException:
        db.close()
        raise
