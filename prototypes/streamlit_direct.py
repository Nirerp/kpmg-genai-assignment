"""Streamlit UI for Part 1 of the KPMG assignment."""

import hashlib
import json
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from openai import AzureOpenAI

from kpmg.form_extraction.ocr import analyze_upload
from kpmg.form_extraction.fields import extract_fields, validate_output
from kpmg.form_extraction.pipeline import ALIASES


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

st.set_page_config(page_title="NII form extraction", page_icon="📄")
st.title("National Insurance form extraction")
st.write("Upload a filled PDF or JPG form. Azure Document Intelligence reads it, then Azure OpenAI maps the filled fields to the requested JSON.")

uploaded = st.file_uploader("Filled form", type=["pdf", "jpg", "jpeg"])
reference_file = st.file_uploader(
    "Reviewed reference JSON (optional, for accuracy comparison)", type=["json"]
)

if uploaded is not None:
    contents = uploaded.getvalue()
    fingerprint = hashlib.sha256(contents).hexdigest()
    if st.button("Extract fields", type="primary"):
        required = [
            "DOCUMENTINTELLIGENCE_ENDPOINT", "DOCUMENTINTELLIGENCE_API_KEY",
            "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_VERSION",
        ]
        missing = [name for name in required if not os.getenv(name)]
        if missing:
            st.error("Missing configuration: " + ", ".join(missing))
        else:
            try:
                with st.spinner("Reading the form and extracting fields…"):
                    ocr = analyze_upload(
                        uploaded.name, contents,
                        os.environ["DOCUMENTINTELLIGENCE_ENDPOINT"],
                        os.environ["DOCUMENTINTELLIGENCE_API_KEY"],
                    )
                    client = AzureOpenAI(
                        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
                        api_key=os.environ["AZURE_OPENAI_API_KEY"],
                        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
                    )
                    result = extract_fields(ocr, ALIASES, client, os.environ["AZURE_OPENAI_DEPLOYMENT"])
                st.session_state["part1_result"] = {"fingerprint": fingerprint, "fields": result}
            except Exception as error:
                st.error(f"Extraction failed ({type(error).__name__}). Check the file and Azure configuration.")

    saved = st.session_state.get("part1_result")
    if saved and saved["fingerprint"] == fingerprint:
        result = saved["fields"]
        reference = None
        if reference_file is not None:
            try:
                reference = json.loads(reference_file.getvalue())
            except (json.JSONDecodeError, UnicodeDecodeError):
                st.error("The reference file is not valid JSON.")
        try:
            report = validate_output(result, reference=reference)
        except ValueError as error:
            st.error(str(error))
            report = validate_output(result)

        st.subheader("Extracted JSON")
        st.json(result)
        st.download_button(
            "Download JSON",
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            file_name="nii_extraction.json",
            mime="application/json",
        )
        st.subheader("Validation")
        st.write(f"Required JSON structure: {'valid' if report['schemaValid'] else 'invalid'}")
        st.write(f"Filled fields: {report['filledFields']} of {report['totalFields']}. Empty fields may be genuinely absent or unreadable.")
        if report["schemaIssues"]:
            st.warning("Schema issues: " + ", ".join(report["schemaIssues"]))
        if report["fieldWarnings"]:
            st.warning("Field checks (review the source; no value was changed): " + ", ".join(report["fieldWarnings"]))
        if "referenceMismatches" in report:
            mismatches = report["referenceMismatches"]
            st.write(f"Reviewed reference comparison: {report['totalFields'] - len(mismatches)} of {report['totalFields']} fields match exactly.")
            if mismatches:
                st.warning("Review these fields: " + ", ".join(mismatches))
        else:
            st.caption("Accuracy needs a reviewed reference or manual inspection; a valid JSON structure alone does not establish accuracy.")
