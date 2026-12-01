"""Build the medical-service index using the supplied Azure embedding deployment."""

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import AzureOpenAI

from kpmg.medical_chat.index import build_index, index_path


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    load_dotenv(ROOT / ".env")
    deployment = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-ada-002")
    client = AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
    )

    def embed(texts: list[str]) -> list[list[float]]:
        response = client.embeddings.create(model=deployment, input=texts)
        return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]

    count = build_index(ROOT / "data/phase_2", index_path(ROOT),
                        embed, deployment)
    print(f"Indexed {count} source records at {index_path(ROOT)}")


if __name__ == "__main__":
    main()
