# Form 283 extraction

Upload a completed Israeli National Insurance Form 283 and get the JSON fields requested in the KPMG assignment. The form can be filled in Hebrew or English.

The app has two processes: a FastAPI service that reads the form, and a Streamlit page that uploads it and shows the result. Azure Document Intelligence reads the text and layout with `prebuilt-layout`; Azure OpenAI maps that output to the requested fields. The service uses the official Python SDKs directly, without an LLM framework or a custom-trained Document Intelligence model.

## Run it locally

You need Python 3.13+, [`uv`](https://docs.astral.sh/uv/), GNU Make, and access to the Azure resources supplied for the assignment. The Makefile launcher currently uses Linux process information; the manual commands below work without it.

1. Create `.env` in the repository root. Use your own endpoint, keys, deployment name, and API version:

   ```dotenv
   DOCUMENTINTELLIGENCE_ENDPOINT=...
   DOCUMENTINTELLIGENCE_API_KEY=...
   AZURE_OPENAI_ENDPOINT=...
   AZURE_OPENAI_API_KEY=...
   AZURE_OPENAI_DEPLOYMENT=...
   AZURE_OPENAI_API_VERSION=...
   ```

   `.env` is ignored by Git. Keep the keys local.

2. Install dependencies and start both services:

   ```bash
   make setup
   make start
   ```

   Open the Streamlit URL printed by `make start` (normally `http://127.0.0.1:8501`). Upload a PDF or JPG, then select **Extract fields** to review or download the JSON.

3. When you are done, stop only the services started by `make start`:

   ```bash
   make stop
   ```

`make status` shows the managed URLs; `make restart` stops and starts both services; `make test` runs the test suite. Logs and process IDs stay in the ignored `.run/` directory. If you already started the API or Streamlit manually on the default ports, stop those terminals first. The launcher will not stop processes it did not start.

If you need different ports, use `make start API_PORT=8009 UI_PORT=8509` and pass the same values to `make restart`. `make stop` reads the ports from its saved state.

### Run without Make

Start the API in one terminal and Streamlit in another:

```bash
uv run uvicorn kpmg.form_extraction.api:app --host 127.0.0.1 --port 8000
```

```bash
uv run --extra ui streamlit run streamlit_app.py
```

The page calls `http://127.0.0.1:8000` by default. Set `EXTRACTION_API_URL` in the Streamlit process if your API is elsewhere. Both processes must stay running while you use the page.

The interface uses only Streamlit and a local [KPMG logo asset](https://commons.wikimedia.org/wiki/File:KPMG_blue_logo.svg).

## How extraction works

1. The API checks the upload type and size. It accepts PDF and JPG files up to 20 MiB.
2. Document Intelligence reads the text, page positions, and checkbox marks. The API then checks the OCR text for labels that identify Form 283.
3. Azure OpenAI receives the OCR text and layout, plus Hebrew field-label aliases. It returns the assignment's English-keyed JSON using a strict JSON schema.
4. The service fills missing or unreadable fields with `""`, checks the JSON shape, and returns the fields directly. The response has no extra wrapper.

The LLM sees OCR output, not the original image. A wrong OCR digit can therefore still appear in a well-formed JSON result.

You can also call the API directly with the included development form:

```bash
mkdir -p data/phase_1/output
umask 077
curl -sS -F "file=@data/phase_1/training/283_ex1.pdf" \
  http://127.0.0.1:8000/v1/extractions > data/phase_1/output/extracted.json
```

`GET /health` checks that the API process is running; it does not contact Azure. FastAPI's interactive API page is at `http://127.0.0.1:8000/docs`.

## Validation: what is checked today

For every extraction, the service checks that the returned JSON has the required keys and that every leaf value is a string. Extra keys are removed, and missing values become empty strings. If the final shape is wrong, the API does not return it as a successful extraction.

The `validate_output` helper can also flag an ID that is not nine digits or fails its checksum, and a mobile number that does not look like a ten-digit Israeli mobile number. These are **warnings**, not automatic corrections. The live API currently uses only the JSON-shape result; it does not send those warnings to Streamlit.

To measure accuracy, a result needs a reference checked against the PDF. The local English-form evaluation script compares every field with reference JSON and lists mismatches. A field count such as “29 of 35 filled” is not an accuracy score: some fields should correctly be blank. Evidence-based field checks and a review report in the UI are still to be built.

### Run the English-form evaluation

The blank form is at `data/phase_1/test/283_raw.pdf`. With the API running, run:

```bash
uv run python -m scripts.generate_english_forms
uv run python -m scripts.evaluate_english_forms
```

The generated forms are fictional, typed English entries on the Hebrew-labeled template. The script calls the live Azure-backed API and writes PDFs, reference JSON, and results to `data/phase_1/synthetic/`. The committed extracted JSON files are snapshots of earlier runs; later runs may differ. This tests a controlled case, not handwriting or a different form layout.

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
│   ├── dev_server.py               Start and stop local services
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
├── data/                            Phase-specific examples and sources
│   ├── README.md
│   ├── phase_1/
│   │   ├── training/              Filled development form and references
│   │   ├── test/                  Held-out forms and blank template
│   │   └── synthetic/             Fictional English-filled examples
│   └── phase_2/                    Six medical-service HTML source files
├── prototypes/
│   └── streamlit_direct.py          Earlier direct-to-Azure prototype
├── streamlit_app.py                 Streamlit entry point
├── Makefile                         Local setup, run, and test commands
├── pyproject.toml
└── uv.lock
```

The phase 1 files support the extraction service and English-form evaluation. The six phase 2 HTML files are source material for the planned medical-services chatbot; the current app does not load them. Selected files under `data/` are committed so reviewers can inspect the examples. Git still ignores any new files there, including `data/phase_1/output/`; add new examples deliberately. The submitted app uses `streamlit_app.py`; the prototype is kept for reference.

Run the tests with `uv run --all-extras python -m unittest discover -s tests -v`.
