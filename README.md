# KPMG GenAI assignment

## Part 1: form extraction service

One independently runnable FastAPI service accepts a PDF or JPG and returns the assignment's **exact English-keyed JSON**. Document Intelligence `prebuilt-layout` performs high-resolution OCR; the official `AzureOpenAI` client maps the OCR evidence to fields. No LLM orchestration framework or custom Document Intelligence model is used.

```text
PDF/JPG ──> POST /v1/extractions ──> OCR ──> Azure OpenAI ──> 35-field JSON
                                      │                         │
                                      └──── validation checks ──┘
```

The service is the backend boundary for a future Streamlit UI. OCR and Azure OpenAI are separate modules inside this service, rather than separately deployed network services.

### Setup

Install dependencies with `uv sync`. Create a local `.env` containing:

```dotenv
DOCUMENTINTELLIGENCE_ENDPOINT=...
DOCUMENTINTELLIGENCE_API_KEY=...
AZURE_OPENAI_ENDPOINT=...
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=gpt-4o
AZURE_OPENAI_API_VERSION=2024-08-01-preview
```

The `.env` file is ignored by Git. Do not put keys in the repository.

### Run

```bash
uv run uvicorn kpmg.form_extraction.api:app --host 127.0.0.1 --port 8000
```

- `GET /health` reports process health without contacting Azure.
- `POST /v1/extractions` accepts one multipart field named `file` containing a PDF or JPG, up to 20 MiB. Its response body is the requested JSON, with no wrapper.
- Documents whose OCR evidence exceeds the single-request budget return HTTP 413. Long-document batching is outside the current form scope.
- `/docs` provides FastAPI's interactive API documentation.

Example request:

```bash
umask 077
curl -sS -F "file=@data/training/283_ex1.pdf" http://127.0.0.1:8000/v1/extractions > extracted.json
```

The service checks file type before calling Azure. Internal validation checks the exact JSON structure; `validate_output` can also compare a result to a reviewed reference and flag ID or phone format issues. A valid structure alone does not establish field accuracy.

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
data/training/          Development example and draft reference
data/test/              Held-out test documents and generated outputs
prototypes/             Earlier direct-to-Azure Streamlit prototype
```

Run tests with `uv run python -m unittest discover -s tests -v`.

The earlier direct-to-Azure Streamlit prototype is preserved at `prototypes/streamlit_direct.py`; it is not yet connected to this service. Development findings and known limitations are in [useful_information.md](useful_information.md).
