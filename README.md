# Form 283 extraction and medical-services chat

This repository contains two parts of a GenAI home assignment:

- **Part 1** turns a filled Israeli National Insurance Form 283 into the requested JSON.
- **Part 2** answers questions about benefits from the supplied Israeli health-fund documents, with citations.

They run as separate local FastAPI services with Streamlit and Gradio frontends. Azure Document Intelligence handles OCR; the official Python `openai` package calls the supplied Azure OpenAI deployments. There is no custom Document Intelligence model, LangChain, LlamaIndex, or other LLM orchestration framework.

## Before you start

You need access to the Azure resources supplied with the assignment, [uv](https://docs.astral.sh/uv/getting-started/installation/), and the project files in this repository. The project requires Python 3.13 or newer; uv can download a compatible Python version during setup. The `make` shortcuts below use GNU Make and Linux process information. On another OS, use the manual commands near the end of this README.

On Linux or macOS, uv can be installed with its official installer:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Copy the [example environment file](.env.example), then fill in the Azure endpoints, keys, API version, and **deployment names** supplied for the assignment:

```bash
cp .env.example .env
```

The example also includes separate GPT-4o, GPT-4o Mini, and ADA 002 deployment settings for Part 2. Replace their example names if your Azure deployments use different names. Keep `.env` local; it is ignored by Git. Install the application and both UI dependencies with:

```bash
make setup
```

## Part 1 — Form 283 field extraction

Upload a PDF or JPG of a filled Form 283. The Streamlit page shows the [requested English-keyed JSON](src/kpmg/form_extraction/output_template.json) and lets you download it. Values the system cannot find or read are `""`.

> **Screenshot slot — Part 1:** Add `assets/phase-1-extraction.png`, showing the Streamlit upload and extracted JSON from a fictional form. Replace this note with `![Part 1: Form 283 upload and extracted JSON](assets/phase-1-extraction.png)`.

### Run it

```bash
make ocr
```

Open **http://127.0.0.1:8501**. The extraction API runs at **http://127.0.0.1:8000**; its interactive docs are at `/docs`. `make ocr` is a shortcut for `make ocr-start`. Use `make ocr-status` to see the managed URLs, `make ocr-logs` to inspect logs, and `make ocr-stop` when finished. `make ocr-restart` restarts this pair of processes. To use other ports, for example, run `make ocr-start API_PORT=8009 UI_PORT=8509`.

You can also call the API directly with the included development form:

```bash
mkdir -p .run
curl -fsS -F "file=@data/phase_1/training/283_ex1.pdf" \
  http://127.0.0.1:8000/v1/extractions > .run/form-result.json
```

### What happens to the document

1. The API accepts PDF/JPG uploads up to 20 MiB and checks the file signature.
2. Document Intelligence's `prebuilt-layout` model reads text, positions, and checkbox marks. The API checks OCR labels to identify Form 283 before field extraction.
3. GPT-4o receives the OCR evidence and Hebrew-to-English field hints. A strict JSON schema constrains the response to the assignment's nested, English-keyed format.
4. The service fills missing leaves with `""`, removes unexpected fields, validates the output shape, and returns the JSON directly.

The API returns an explicit error for an unrelated document (HTTP 422), an invalid upload (400), an oversized or overly complex document (413), missing Azure configuration (503), or a failed Azure extraction (502). Streamlit shows the error instead of presenting it as a successful result.

### How validation is measured

`validate_output` checks that all 35 leaf fields have the required shape and string values. It also reports filled and empty counts and warns about an invalid Israeli ID checksum or mobile-number format. These warnings do **not** change OCR digits. The live API enforces the schema; it does not currently show the warning report in Streamlit.

For accuracy, the evaluation script compares each field against a reference JSON checked against the source PDF. With the Part 1 API running:

```bash
uv run python -m scripts.evaluate_english_forms
```

The two included English-filled examples are fictional, typed values on the Hebrew-labeled blank form. In the latest local check, both matched their references on 35/35 fields. The supplied Hebrew development form also matched its reviewed draft reference on 35/35 fields, with an ID checksum warning. These are checks on these examples, not a general accuracy claim for handwriting or other layouts.

## Part 2 — Medical-services assistant

The Gradio chat collects a user's name, ID, gender, age, health fund, card number, and membership tier conversationally. Users can send everything in one message or answer over several turns. GPT-4o Mini extracts details and chooses follow-up questions; deterministic checks enforce ID, age, card-number, HMO, and tier validity. The user reviews a summary and explicitly confirms it before benefit Q&A begins. GPT-4o Mini interprets the confirmation in the user’s own words. Changing a profile field requires a fresh review.

> **Screenshot slot — Part 2:** Add `assets/phase-2-cited-answer.png`, showing a Gradio answer in Hebrew with inline `[1]` references and the numbered source list visible. Use a fictional profile. Replace this note with `![Part 2: cited medical-services answer](assets/phase-2-cited-answer.png)`.

### Run it

First build the local index from the six supplied HTML files, then start the chat API and Gradio page:

```bash
make chat-index
make chat-start
```

Open **http://127.0.0.1:7860**. The chat API runs at **http://127.0.0.1:8001**. Press Enter or click **Send** to submit; Shift+Enter adds a line. `make chat-status`, `make chat-stop`, `make chat-restart`, and `make chat-logs` manage this stack. Rebuild the index after changing the HTML files or the ADA 002 deployment. The default index is `.run/chat-index.sqlite`. To choose another location, set `CHAT_INDEX_PATH` in `.env` before building the index and starting the API. Relative paths resolve from the repository root.

### How answers are sourced

The index stores individual benefit records in SQLite with FTS5/BM25 text search and ADA 002 vectors. Retrieval filters by the user's health fund and tier, then combines keyword and vector rankings. GPT-4o receives only the retrieved records and returns claims with source IDs and exact evidence quotes. The service checks IDs, quotes, amounts, and a second model verdict before showing an answer. Citations point to the supplied filename, row, and excerpt; an unsupported answer receives no invented citation.

The FastAPI service does not keep user sessions. The current browser tab keeps the profile and transcript in `sessionStorage` and sends the necessary state with each request. **New chat** clears that tab's session. Separate tabs can use the API concurrently. The UI keeps a failed question and an error visible if a request fails, with a request ID to locate the corresponding JSON log and trace. Logs omit names, IDs, card numbers, questions, and full answers.

Invalid requests return HTTP 422; Q&A before profile confirmation returns 409. Azure or grounding failures return 502, and an unavailable or stale index returns 503. API events and OpenTelemetry spans are written as structured JSON under `.run/`.

The system answers in Hebrew and English. It uses only the six supplied HTML files as its knowledge base, so it cannot establish benefits beyond those files. A cited answer is still worth checking against its source when eligibility matters.

To inspect retrieval quality on seven reviewed questions (without measuring final answer accuracy), run:

```bash
uv run python -m scripts.evaluate_chat_retrieval
```

## Tests and manual startup

Run the unit and integration tests, then check that the package builds:

```bash
make test
uv build
```

CI runs these checks on pull requests without Azure credentials. Live OCR, extraction, and chat calls require the local `.env`.

For this submission, local smoke checks also covered a filled Hebrew form, two controlled English-filled forms, rejection of an unrelated PDF, one-message profile collection and confirmation, and cited answers for all three health funds. Those checks supplement the tests; they do not establish accuracy on unseen documents or conversations.

To run without the Linux-oriented Make launchers, start each command in its own terminal after `uv sync --locked --extra ui`:

```bash
uv run uvicorn kpmg.form_extraction.api:app --host 127.0.0.1 --port 8000
uv run --extra ui streamlit run streamlit_app.py
```

For Part 2, build the index with `uv run python -m scripts.build_chat_index`, then run:

```bash
uv run uvicorn kpmg.medical_chat.api:app --host 127.0.0.1 --port 8001
uv run --extra ui python medical_chat_app.py
```

## Repository map

```text
.
├── assets/                      Logo and suggested screenshot location
├── data/phase_1/               Supplied and synthetic form examples
├── data/phase_2/               Six supplied medical-services HTML files
├── scripts/                    Local launchers, indexing, and evaluations
├── src/kpmg/
│   ├── form_extraction/        OCR, field extraction, validation, API
│   ├── medical_chat/           Collection, retrieval, Q&A, API, telemetry
│   └── ui/                     Streamlit API client
├── tests/                      API, extraction, search, chat, and UI tests
├── .env.example                Azure configuration template (no secrets)
├── streamlit_app.py            Part 1 UI
├── medical_chat_app.py         Part 2 UI
├── Makefile                    Local setup and run commands
├── pyproject.toml
└── uv.lock
```

The committed sample forms contain identity and medical fields. Review them before changing the repository's visibility. The original assignment brief and local credentials are not tracked in this repository.
