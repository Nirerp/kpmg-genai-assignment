"""Scoped BM25 and vector retrieval with reciprocal rank fusion."""

from array import array
from dataclasses import dataclass
import math
import re
import sqlite3

from .index import EMBEDDING_DIMENSION
from .kb import HMOS, TIERS, KnowledgeRecord


@dataclass(frozen=True)
class SearchHit:
    record: KnowledgeRecord
    score: float
    lexical_rank: int | None
    vector_rank: int | None


def _record(row: tuple) -> KnowledgeRecord:
    return KnowledgeRecord(
        source_id=row[0], source_file=row[1], source_row=row[2],
        category=row[3], service=row[4], hmo=row[5], tier=row[6],
        benefit=row[7], kind=row[8], external_url=row[9],
    )


def _cosine(left: list[float], right: bytes) -> float:
    values = array("f")
    values.frombytes(right)
    if len(values) != EMBEDDING_DIMENSION:
        raise ValueError("Index contains a malformed vector")
    dot = sum(a * b for a, b in zip(left, values, strict=True))
    norms = math.sqrt(sum(x * x for x in left) * sum(x * x for x in values))
    return dot / norms if norms else 0.0


def search(db: sqlite3.Connection, question: str, hmo: str, tier: str | None,
           query_vector: list[float] | None, *, mode: str = "hybrid",
           limit: int = 8) -> list[SearchHit]:
    """Rank eligible benefits and public contacts within the requested health fund."""
    if hmo not in HMOS or (tier is not None and tier not in TIERS) or not question.strip():
        raise ValueError("Question and HMO are required; tier must be valid when supplied")
    if mode not in ("exact", "bm25", "vector", "hybrid") or not 1 <= limit <= 30:
        raise ValueError("Invalid retrieval mode or limit")
    if mode in ("vector", "hybrid") and (
        query_vector is None or len(query_vector) != EMBEDDING_DIMENSION
    ):
        raise ValueError("Expected a 1536-dimensional query embedding")

    candidates = {
        row[0]: (row, _record(row)) for row in db.execute(
            "SELECT source_id, source_file, source_row, category, service, hmo, "
            "tier, benefit, kind, external_url, vector FROM records "
            "WHERE hmo=? AND (tier=? OR tier IS NULL)", (hmo, tier)
        )
    }
    depth = max(20, limit * 4)
    lexical: list[str] = []
    if mode == "exact":
        lexical = sorted(source_id for source_id, (_, record) in candidates.items()
                         if record.kind == "benefit" and
                         record.service.split(" (", 1)[0].casefold()
                         in question.casefold())[:depth]
    if mode in ("bm25", "hybrid"):
        tokens = re.findall(r"\w+", question, flags=re.UNICODE)
        if tokens:
            expression = " OR ".join('"' + token.replace('"', '') + '"'
                                     for token in tokens[:24])
            lexical = [row[0] for row in db.execute(
                "SELECT records.source_id FROM records_fts "
                "JOIN records ON records.source_id=records_fts.source_id "
                "WHERE records_fts MATCH ? AND records.hmo=? "
                "AND (records.tier=? OR records.tier IS NULL) "
                "ORDER BY bm25(records_fts), records.source_id LIMIT ?",
                (expression, hmo, tier, depth),
            )]

    vector: list[str] = []
    if mode in ("vector", "hybrid") and query_vector and any(query_vector):
        ranked = sorted(
            ((_cosine(query_vector, row[10]), source_id)
             for source_id, (row, _) in candidates.items()),
            key=lambda pair: (-pair[0], pair[1]),
        )
        vector = [source_id for score, source_id in ranked[:depth] if score > 0]

    lexical_ranks = {source_id: rank for rank, source_id in enumerate(lexical, 1)}
    vector_ranks = {source_id: rank for rank, source_id in enumerate(vector, 1)}
    fused = []
    for source_id in lexical_ranks.keys() | vector_ranks.keys():
        lex = lexical_ranks.get(source_id)
        vec = vector_ranks.get(source_id)
        score = (1 / (60 + lex) if lex else 0) + (1 / (60 + vec) if vec else 0)
        fused.append(SearchHit(candidates[source_id][1], score, lex, vec))
    return sorted(fused, key=lambda hit: (-hit.score, hit.record.source_id))[:limit]
