"""Document Intelligence Layout adapter for uploaded forms."""

import io
from pathlib import Path

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentAnalysisFeature
from azure.core.credentials import AzureKeyCredential


def validate_upload(filename: str, contents: bytes) -> str:
    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in {"pdf", "jpg", "jpeg"}:
        raise ValueError("Upload a PDF or JPG image")
    if not contents:
        raise ValueError("The uploaded file is empty")
    if extension == "pdf" and not contents.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF")
    if extension in {"jpg", "jpeg"} and not contents.startswith(b"\xff\xd8\xff"):
        raise ValueError("The uploaded file is not a valid JPG image")
    return extension


def analyze_upload(filename: str, contents: bytes, endpoint: str, api_key: str) -> dict:
    """Analyze all pages with high-resolution prebuilt Layout OCR."""
    validate_upload(filename, contents)
    client = DocumentIntelligenceClient(endpoint, AzureKeyCredential(api_key))
    result = client.begin_analyze_document(
        "prebuilt-layout",
        body=io.BytesIO(contents),
        features=[DocumentAnalysisFeature.OCR_HIGH_RESOLUTION],
    ).result()
    return result.as_dict()
