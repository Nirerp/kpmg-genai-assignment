# KPMG GenAI assignment

## Part 1: form extraction service and UI

One independently runnable FastAPI service accepts a PDF or JPG and returns the assignment's **exact English-keyed JSON**. Document Intelligence `prebuilt-layout` performs high-resolution OCR; the official `AzureOpenAI` client maps the OCR evidence to fields. No LLM orchestration framework or custom Document Intelligence model is used.

```text
PDF/JPG ──> POST /v1/extractions ──> OCR ──> Azure OpenAI ──> 35-field JSON
                                      │                         │
                                      └──── validation checks ──┘
```

The Streamlit UI calls the FastAPI service. OCR and Azure OpenAI are separate modules inside that service, rather than separately deployed network services.

### Setup

Install dependencies with `uv sync --extra ui`. Create a local `.env` containing:

```dotenv
DOCUMENTINTELLIGENCE_ENDPOINT=...
DOCUMENTINTELLIGENCE_API_KEY=...
AZURE_OPENAI_ENDPOINT=...
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=gpt-4o
AZURE_OPENAI_API_VERSION=2024-08-01-preview
```

The `.env` file is ignored by Git. Do not put keys in the repository.

### Run the API and UI

In one terminal, start the API:

```bash
uv run uvicorn kpmg.form_extraction.api:app --host 127.0.0.1 --port 8000
```

In another terminal, start Streamlit and open the local URL it prints:

```bash
uv run --extra ui streamlit run streamlit_app.py
```

The UI connects to `http://127.0.0.1:8000` by default. Set `EXTRACTION_API_URL` in the UI process if the API is elsewhere. Azure credentials are used by the API; the UI does not need them. Upload one PDF/JPG, click **Extract fields**, then inspect or download the JSON.

The assignment demo uses only Streamlit for its interface and theme. Its local KPMG logo asset comes from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:KPMG_blue_logo.svg); no separate frontend build tools are needed.

- `GET /health` reports process health without contacting Azure.
- `POST /v1/extractions` accepts one multipart field named `file` containing a PDF or JPG, up to 20 MiB. Its response body is the requested JSON, with no wrapper.
- After OCR, the service checks for Form 283's institution, injury-date, and applicant-name labels. An unrelated document returns HTTP 422 before Azure OpenAI is called. A badly scanned Form 283 could also fail this check and should be reviewed manually.
- Uploads over 20 MiB and documents whose OCR evidence exceeds the single-request budget both return HTTP 413 with distinct error codes and UI messages. Long-document batching is outside the current form scope.
- `/docs` provides FastAPI's interactive API documentation.

Example request:

```bash
umask 077
curl -sS -F "file=@data/training/283_ex1.pdf" http://127.0.0.1:8000/v1/extractions > extracted.json
```

The service checks file type before calling Azure. Internal validation checks the exact JSON structure; `validate_output` can also compare a result to a reviewed reference and flag ID or phone format issues. A valid structure alone does not establish field accuracy.

### Synthetic English examples

Place the supplied blank `283_raw.pdf` at `data/test/283_raw.pdf`, then run:

```bash
uv run python -m scripts.generate_english_forms
uv run python -m scripts.evaluate_english_forms  # while the API is running
```

The generated PDFs, reference JSON, and extracted JSON stay in ignored `data/synthetic/`. These are fictional, digitally typed English entries on the Hebrew-labeled form. They test that controlled case, not handwriting or a different layout. The evaluation command calls the live Azure-backed API.

### Repository structure

```text
src/kpmg/form_extraction/
  api.py                HTTP upload boundary
  pipeline.py           OCR → field extraction orchestration and configuration
  ocr.py                Document Intelligence adapter
  fields.py             Azure OpenAI extraction and validation
  output_template.json  Required JSON structure
  field_aliases.json    Hebrew field-label mapping
tests/                  API and extraction contract tests
src/kpmg/ui/            HTTP client for the Streamlit UI
streamlit_app.py        Upload and JSON result interface
.streamlit/config.toml  UI color and typography theme
assets/kpmg-logo.svg  Local logo asset used by the UI
data/training/          Development example and draft reference
data/test/              Held-out test documents and generated outputs
prototypes/             Earlier direct-to-Azure Streamlit prototype
```

Run tests with `uv run --all-extras python -m unittest discover -s tests -v`.

The earlier direct-to-Azure Streamlit prototype is preserved at `prototypes/streamlit_direct.py`; use `streamlit_app.py` for the service-backed flow. Personal development notes, if present, stay in the local ignored `useful_information.md` file.
