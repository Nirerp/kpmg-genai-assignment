"""Compare generated English-filled forms with a running extraction API.

Run the API first, then: uv run python -m scripts.evaluate_english_forms
Generated PDFs, references, and results are written under data/phase_1/synthetic.
"""

import json
import os
from pathlib import Path

from kpmg.form_extraction.fields import validate_output
from kpmg.ui.api_client import extract_document

from .generate_english_forms import generate_all


def evaluate() -> bool:
    all_match = True
    for pdf, reference_path in generate_all():
        reference = json.loads(reference_path.read_text())
        result = extract_document(
            pdf.name, pdf.read_bytes(),
            base_url=os.getenv("EXTRACTION_API_URL", "http://127.0.0.1:8000"),
        )
        result_path = pdf.with_suffix(".extracted.json")
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        os.chmod(result_path, 0o600)
        report = validate_output(result, reference=reference)
        mismatches = report["referenceMismatches"]
        print(f"{pdf.stem}: schema={report['schemaValid']}; "
              f"exact fields={report['totalFields'] - len(mismatches)}/{report['totalFields']}")
        print("  mismatches:", ", ".join(mismatches) or "none")
        print("  warnings:", ", ".join(report["fieldWarnings"]) or "none")
        all_match &= report["schemaValid"] and not mismatches
    return all_match


if __name__ == "__main__":
    raise SystemExit(0 if evaluate() else 1)
