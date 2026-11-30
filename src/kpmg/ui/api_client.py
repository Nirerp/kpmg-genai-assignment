"""HTTP boundary between the Streamlit UI and extraction service."""

import httpx


class ExtractionError(Exception):
    """A user-facing extraction failure."""


def extract_document(
    filename: str,
    contents: bytes,
    *,
    base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Send one document to the backend and return its direct JSON body."""
    timeout = httpx.Timeout(120.0, connect=5.0)
    try:
        with httpx.Client(base_url=base_url, timeout=timeout, transport=transport) as client:
            response = client.post(
                "/v1/extractions",
                files={"file": (filename, contents)},
            )
    except httpx.ConnectError as error:
        raise ExtractionError("Cannot connect. Start the extraction API and try again.") from error
    except httpx.TimeoutException as error:
        raise ExtractionError("The request timed out. Try again with a smaller document.") from error
    except httpx.RequestError as error:
        raise ExtractionError("Could not reach the extraction API. Try again.") from error

    if response.status_code == 400:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        raise ExtractionError(detail if isinstance(detail, str) else "The file is invalid.")
    if response.status_code == 413:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        if isinstance(detail, dict) and detail.get("code") == "document_too_complex":
            raise ExtractionError("This document has too much text for one extraction. Try a shorter Form 283.")
        raise ExtractionError("The file exceeds the 20 MiB upload limit.")
    if response.status_code == 422:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        if isinstance(detail, dict) and detail.get("code") == "unsupported_form":
            raise ExtractionError("This document does not look like Form 283. Upload a National Insurance Form 283.")
        raise ExtractionError("This document could not be processed. Check the file and try again.")
    if response.status_code == 503:
        raise ExtractionError("The extraction API is not configured. Check its Azure settings.")
    if response.is_error:
        raise ExtractionError("Extraction failed. Check the API logs and try again.")

    try:
        result = response.json()
    except ValueError as error:
        raise ExtractionError("The extraction API returned an invalid response.") from error
    if not isinstance(result, dict):
        raise ExtractionError("The extraction API returned an invalid response.")
    return result
