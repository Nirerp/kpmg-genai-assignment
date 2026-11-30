"""HTTP boundary for PDF/JPG to the assignment's exact JSON structure."""

from functools import lru_cache
from typing import Annotated

from azure.core.exceptions import AzureError
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from openai import APIError

from .ocr import validate_upload
from .fields import EvidenceTooLargeError
from .pipeline import ConfigurationError, ExtractionPipeline, UnsupportedFormError


MAX_UPLOAD_BYTES = 20 * 1024 * 1024
app = FastAPI(title="NII Form Extraction", version="1.0.0")


@lru_cache(maxsize=1)
def get_extractor() -> ExtractionPipeline:
    try:
        return ExtractionPipeline.from_environment()
    except ConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/extractions")
def extract_document(
    file: Annotated[UploadFile, File(description="PDF or JPG form")],
    extractor: Annotated[ExtractionPipeline, Depends(get_extractor)],
) -> dict:
    contents = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 20 MiB")
    try:
        validate_upload(file.filename or "", contents)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    try:
        return extractor.extract(file.filename or "", contents)
    except UnsupportedFormError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "unsupported_form", "message": str(error)},
        ) from error
    except EvidenceTooLargeError as error:
        raise HTTPException(
            status_code=413,
            detail={"code": "document_too_complex", "message": str(error)},
        ) from error
    except (AzureError, APIError, ValueError) as error:
        raise HTTPException(status_code=502, detail="Document extraction failed") from error
