"""Upload a form and display the extraction service's JSON response."""

import hashlib
import json
import os
from pathlib import Path

import streamlit as st

from kpmg.ui import api_client


MAX_UPLOAD_BYTES = 20 * 1024 * 1024
LOGO = Path(__file__).resolve().parent / "assets/kpmg-logo.svg"

st.set_page_config(page_title="KPMG | Form 283 extraction", page_icon="📄", layout="centered")
st.html("""
<style>
.stApp {
    background: linear-gradient(145deg, #E4F0FF 0%, #F4F9FF 62%, #EAF4FF 100%);
}
</style>
""")
st.image(str(LOGO), width=145, alt="KPMG logo")
st.title("Form 283 extraction")
st.write("Upload a completed National Insurance form, then review its extracted fields.")

with st.container(border=True):
    st.subheader("1. Upload document")
    st.caption("PDF or JPG, up to 20 MiB")
    uploaded = st.file_uploader("Choose a form", type=["pdf", "jpg", "jpeg"])
    contents = uploaded.getvalue() if uploaded is not None else None
    fingerprint = hashlib.sha256(contents).hexdigest() if contents is not None else None
    identity = (uploaded.name, fingerprint) if uploaded is not None else None
    if st.session_state.get("upload_identity") != identity:
        st.session_state.pop("extraction_result", None)
        st.session_state["upload_identity"] = identity

    if uploaded is not None:
        st.caption(f"Selected: {uploaded.name} · {len(contents) / 1024 / 1024:.1f} MiB")
        if len(contents) > MAX_UPLOAD_BYTES:
            st.error("The file exceeds the 20 MiB upload limit.")

    can_extract = uploaded is not None and len(contents) <= MAX_UPLOAD_BYTES
    if st.button("Extract fields", type="primary", disabled=not can_extract):
        try:
            with st.spinner("Reading the form and extracting fields…"):
                result = api_client.extract_document(
                    uploaded.name,
                    contents,
                    base_url=os.getenv("EXTRACTION_API_URL", "http://127.0.0.1:8000"),
                )
            st.session_state["extraction_result"] = {
                "identity": identity,
                "fields": result,
            }
        except api_client.ExtractionError as error:
            st.session_state.pop("extraction_result", None)
            st.error(str(error))

saved = st.session_state.get("extraction_result")
if saved is not None and identity is not None and saved["identity"] == identity:
    with st.container(border=True):
        st.subheader("2. Review extracted JSON")
        st.success("Extraction complete. Review the values against the form.")
        st.json(saved["fields"])
        st.caption("An empty string can mean a field was blank or could not be read.")
        st.download_button(
            "Download JSON",
            data=json.dumps(saved["fields"], ensure_ascii=False, indent=2) + "\n",
            file_name="nii_extraction.json",
            mime="application/json",
        )
