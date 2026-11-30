"""Orchestrate the OCR-to-fields pipeline without HTTP or UI concerns."""

import json
import os
import unicodedata
from pathlib import Path

from dotenv import load_dotenv
from openai import AzureOpenAI

from .fields import extract_fields, validate_output
from .ocr import analyze_upload


ALIASES = json.loads(Path(__file__).with_name("field_aliases.json").read_text())
REQUIRED_SETTINGS = (
    "DOCUMENTINTELLIGENCE_ENDPOINT",
    "DOCUMENTINTELLIGENCE_API_KEY",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_DEPLOYMENT",
    "AZURE_OPENAI_API_VERSION",
)


class ConfigurationError(RuntimeError):
    """Required Azure settings are missing."""


class UnsupportedFormError(ValueError):
    """OCR did not identify the expected Form 283 template."""


def is_form_283(ocr: dict) -> bool:
    """Require the institution, injury-date, and applicant-name labels."""
    content = " ".join(unicodedata.normalize("NFKC", ocr.get("content") or "").split())
    return all(label in content for label in (
        "המוסד לביטוח לאומי",
        "תאריך הפגיעה",
        "שם משפחה",
    ))


class ExtractionPipeline:
    def __init__(self, settings: dict[str, str]):
        self.settings = settings
        self.client = AzureOpenAI(
            azure_endpoint=settings["AZURE_OPENAI_ENDPOINT"],
            api_key=settings["AZURE_OPENAI_API_KEY"],
            api_version=settings["AZURE_OPENAI_API_VERSION"],
        )

    @classmethod
    def from_environment(cls) -> "ExtractionPipeline":
        load_dotenv()
        missing = [name for name in REQUIRED_SETTINGS if not os.getenv(name)]
        if missing:
            raise ConfigurationError("Missing Azure configuration: " + ", ".join(missing))
        return cls({name: os.environ[name] for name in REQUIRED_SETTINGS})

    def extract(self, filename: str, contents: bytes) -> dict:
        ocr = analyze_upload(
            filename,
            contents,
            self.settings["DOCUMENTINTELLIGENCE_ENDPOINT"],
            self.settings["DOCUMENTINTELLIGENCE_API_KEY"],
        )
        if not is_form_283(ocr):
            raise UnsupportedFormError("Form 283 markers were not found")
        fields = extract_fields(ocr, ALIASES, self.client, self.settings["AZURE_OPENAI_DEPLOYMENT"])
        if not validate_output(fields)["schemaValid"]:
            raise ValueError("Extraction did not match the required JSON schema")
        return fields
