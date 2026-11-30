"""Upload a form and display the extraction service's JSON response."""

import hashlib
import json
import os

import streamlit as st

from kpmg.ui import api_client


MAX_UPLOAD_BYTES = 20 * 1024 * 1024

st.set_page_config(page_title="NII form extraction", page_icon="📄", layout="centered")
st.title("Form extraction")
st.write("Turn a filled National Insurance form into structured JSON.")

st.subheader("Upload a form")
uploaded = st.file_uploader("Choose a PDF or JPG", type=["pdf", "jpg", "jpeg"])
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
    st.success("Extraction complete. Review the values against the form.")
    st.subheader("Extracted JSON")
    st.json(saved["fields"])
    st.caption("An empty string can mean a field was blank or could not be read.")
    st.download_button(
        "Download JSON",
        data=json.dumps(saved["fields"], ensure_ascii=False, indent=2) + "\n",
        file_name="nii_extraction.json",
        mime="application/json",
    )
