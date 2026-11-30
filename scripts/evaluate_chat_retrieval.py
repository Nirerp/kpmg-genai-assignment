"""Compare BM25, vector, and hybrid retrieval against reviewed source IDs."""

import os
from pathlib import Path
from contextlib import closing

from dotenv import load_dotenv
from openai import AzureOpenAI

from kpmg.medical_chat.index import open_index
from kpmg.medical_chat.retrieval import search


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("דיקור סיני", "מכבי", "זהב", "alternative_services:r1:maccabi:gold"),
    ("What is my acupuncture discount?", "מכבי", "ארד",
     "alternative_services:r1:maccabi:bronze"),
    ("מה ההטבה על טיפול בגמגום?", "מאוחדת", "כסף",
     "communication_clinic_services:r2:meuhedet:silver"),
    ("What benefit do I get for dental cleaning?", "כללית", "זהב",
     "dentel_services:r1:clalit:gold"),
    ("מה ההטבה על משקפי ראייה?", "מאוחדת", "כסף",
     "optometry_services:r2:meuhedet:silver"),
    ("What is my benefit for pregnancy monitoring?", "כללית", "ארד",
     "pragrency_services:r1:clalit:bronze"),
    ("הנחה על סדנת הפסקת עישון", "מכבי", "זהב",
     "workshops_services:r1:maccabi:gold"),
]


def main() -> None:
    load_dotenv(ROOT / ".env")
    deployment = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-ada-002")
    client = AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
    )
    totals = {mode: 0 for mode in ("exact", "bm25", "vector", "hybrid")}
    with closing(open_index(ROOT / "data/phase_2", ROOT / ".run/chat-index.sqlite",
                            deployment)) as db:
        for question, hmo, tier, expected in CASES:
            results = {mode: [hit.record.source_id for hit in
                              search(db, question, hmo, tier, None, mode=mode, limit=3)]
                       for mode in ("exact", "bm25")}
            vector = client.embeddings.create(model=deployment, input=question).data[0].embedding
            results.update({mode: [hit.record.source_id for hit in
                                   search(db, question, hmo, tier, vector, mode=mode,
                                          limit=3)]
                            for mode in ("vector", "hybrid")})
            for mode, ids in results.items():
                totals[mode] += expected in ids
            print(f"{question}: " + ", ".join(
                f"{mode}={'hit' if expected in ids else 'miss'}"
                for mode, ids in results.items()))
    print("hit@3: " + ", ".join(f"{mode}={score}/{len(CASES)}"
                               for mode, score in totals.items()))


if __name__ == "__main__":
    main()
