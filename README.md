# Form 283 extraction

Upload a completed Israeli National Insurance Form 283 and get the JSON fields requested in the KPMG assignment. The form can be filled in Hebrew or English.

The app has two processes: a FastAPI service that reads the form, and a Streamlit page that uploads it and shows the result. Azure Document Intelligence reads the text and layout with `prebuilt-layout`; Azure OpenAI maps that output to the requested fields. The service uses the official Python SDKs directly, without an LLM framework or a custom-trained Document Intelligence model.

## Run it locally

You need Python 3.13+, [`uv`](https://docs.astral.sh/uv/), and access to the Azure resources supplied for the assignment.

1. Install the project and UI dependencies:

   ```bash
   uv sync --extra ui
   ```

2. Create `.env` in the repository root. Use your own endpoint, keys, deployment name, and API version:

   ```dotenv
   DOCUMENTINTELLIGENCE_ENDPOINT=...
   DOCUMENTINTELLIGENCE_API_KEY=...
   AZURE_OPENAI_ENDPOINT=...
   AZURE_OPENAI_API_KEY=...
   AZURE_OPENAI_DEPLOYMENT=...
   AZURE_OPENAI_API_VERSION=...
   ```

   `.env` is ignored by Git. Keep the keys local.

3. Start the API in one terminal:

   ```bash
   uv run uvicorn kpmg.form_extraction.api:app --host 127.0.0.1 --port 8000
   ```

4. Start Streamlit in another terminal:

   ```bash
   uv run --extra ui streamlit run streamlit_app.py
   ```

Open the URL Streamlit prints, upload a PDF or JPG, and select **Extract fields**. You can review the JSON on the page or download it. **Both processes need to be running:** the page calls the API at `http://127.0.0.1:8000` by default. If your API uses a different address, set `EXTRACTION_API_URL` in the Streamlit process.

The interface uses only Streamlit and a local [KPMG logo asset](https://commons.wikimedia.org/wiki/File:KPMG_blue_logo.svg).

## How extraction works

1. The API checks the upload type and size. It accepts PDF and JPG files up to 20 MiB.
2. Document Intelligence reads the text, page positions, and checkbox marks. The API then checks the OCR text for labels that identify Form 283.
3. Azure OpenAI receives the OCR text and layout, plus Hebrew field-label aliases. It returns the assignment's English-keyed JSON using a strict JSON schema.
4. The service fills missing or unreadable fields with `""`, checks the JSON shape, and returns the fields directly. The response has no extra wrapper.

The LLM sees OCR output, not the original image. A wrong OCR digit can therefore still appear in a well-formed JSON result.

You can also call the API directly. First copy the supplied `283_ex1.pdf` to `data/training/`; the `data/` folder is local and not included in a fresh clone:

```bash
mkdir -p data/output
umask 077
curl -sS -F "file=@data/training/283_ex1.pdf" \
  http://127.0.0.1:8000/v1/extractions > data/output/extracted.json
```

`GET /health` checks that the API process is running; it does not contact Azure. FastAPI's interactive API page is at `http://127.0.0.1:8000/docs`.

## Validation: what is checked today

For every extraction, the service checks that the returned JSON has the required keys and that every leaf value is a string. Extra keys are removed, and missing values become empty strings. If the final shape is wrong, the API does not return it as a successful extraction.

The `validate_output` helper can also flag an ID that is not nine digits or fails its checksum, and a mobile number that does not look like a ten-digit Israeli mobile number. These are **warnings**, not automatic corrections. The live API currently uses only the JSON-shape result; it does not send those warnings to Streamlit.

To measure accuracy, a result needs a reference checked against the PDF. The local English-form evaluation script compares every field with reference JSON and lists mismatches. A field count such as “29 of 35 filled” is not an accuracy score: some fields should correctly be blank. Evidence-based field checks and a review report in the UI are still to be built.

### Run the English-form evaluation

Put the supplied blank form at `data/test/283_raw.pdf`. With the API running, run:

```bash
uv run python -m scripts.generate_english_forms
uv run python -m scripts.evaluate_english_forms
```

The generated forms are fictional, typed English entries on the Hebrew-labeled template. The script calls the live Azure-backed API and writes PDFs, reference JSON, and results to the ignored `data/synthetic/` folder. It tests this controlled case, not handwriting or a different form layout.

## Error handling

- **Cannot connect:** Streamlit is running, but the API is not reachable. Start the API in a second terminal and check `EXTRACTION_API_URL` if you changed its address.
- **Invalid file (HTTP 400):** The upload is empty, has an unsupported extension, or does not begin with the expected PDF/JPG file signature.
- **Wrong form (HTTP 422):** OCR did not find the Form 283 labels. An unrelated PDF gets this error before Azure OpenAI runs. A badly scanned Form 283 may also need manual review.
- **Document limit (HTTP 413):** The upload exceeds 20 MiB, or OCR produced more text than one extraction request supports. Streamlit shows different messages for these cases.
- **Azure or extraction failure (HTTP 502):** The API could not finish extraction. The UI hides internal error details; check the Azure settings and service availability.
- **Missing Azure settings (HTTP 503):** Check the API process's `.env` values. The health endpoint can still respond even when these settings are missing.

## Project layout

```text
.
├── .streamlit/
│   └── config.toml                 Streamlit theme
├── assets/
│   └── kpmg-logo.svg              Local logo
├── scripts/
│   ├── generate_english_forms.py  Make synthetic English-filled PDFs
│   └── evaluate_english_forms.py  Compare their results with references
├── src/kpmg/
│   ├── form_extraction/
│   │   ├── api.py                  FastAPI upload endpoint
│   │   ├── pipeline.py             OCR → field extraction flow
│   │   ├── ocr.py                  Document Intelligence adapter
│   │   ├── fields.py               Azure OpenAI call and validation helpers
│   │   ├── field_aliases.json      Hebrew-to-English label hints
│   │   └── output_template.json    Required JSON shape
│   └── ui/
│       └── api_client.py           Streamlit's HTTP client
├── tests/                           API, field, UI, and synthetic-form tests
├── data/                            Local examples and results; ignored by Git
│   ├── training/
│   ├── test/
│   └── synthetic/
├── prototypes/
│   └── streamlit_direct.py          Earlier direct-to-Azure prototype
├── streamlit_app.py                 Streamlit entry point
├── pyproject.toml
└── uv.lock
```

The `data/` directory is only in the local working copy. The submitted app uses `streamlit_app.py`; the prototype is kept for reference.

Run the tests with `uv run --all-extras python -m unittest discover -s tests -v`.
