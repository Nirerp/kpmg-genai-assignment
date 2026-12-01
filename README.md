# KPMG GenAI assignment

This repository contains two small services: Form 283 field extraction and a medical-services chatbot. Both accept Hebrew or English input and use the supplied Azure deployments through the official Python SDKs.

## Part 1: Form 283 extraction

Upload a completed Israeli National Insurance Form 283 and get the requested JSON fields. The form can be filled in Hebrew or English.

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

## Part 2: Medical-services chat

The chatbot answers questions about services from the six HTML files in `data/phase_2/`. It greets the user when a new chat opens. The user can provide their name, Israeli ID, gender, age, health fund, card number, and membership tier in one message or over several turns. GPT-4o Mini extracts the details, asks about anything missing or invalid, and shows a summary for explicit confirmation; the UI has no fixed questionnaire. After confirmation, the Q&A phase uses GPT-4o and cites the source records used for each answer. Claim verification checks the cited benefit text together with its service, HMO, and tier, so those source labels can be stated without being mistaken for unsupported facts. If the first verification rejects a claim, the chatbot retries once with the same evidence; if both checks reject it, it reports insufficient support without citing the rejected claim. Public health-fund phone numbers can also be answered with a citation during collection, because they do not depend on membership tier.

Add these deployment names to the same local `.env` file. The defaults shown here work when the Azure deployments have these names:

```dotenv
AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4o
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-ada-002
```

The collection deployment is currently named `gpt-4o-mini`. The Azure endpoint, key, and API version from Part 1 are also required. Do not commit `.env`.

Build the search index once, then start the separate chat stack:

```bash
make setup
make chat-index
make chat-start
```

Open the Gradio URL printed by `make chat-start` (normally `http://127.0.0.1:7860`). Press **Enter** to send a message or **Shift+Enter** to add a line; the Send button works too. Your message appears immediately with a temporary `...` assistant bubble while the API works. The chat API normally listens on port 8001. `make chat-status` shows both URLs; `make chat-stop` stops only the chat processes; `make chat-restart` restarts them. To choose other ports, pass `CHAT_API_PORT=8011 CHAT_UI_PORT=7861` to `make chat-start`. Part 1's `make start` and `make stop` remain separate.

The index is a local, ignored SQLite file at `.run/chat-index.sqlite`. It holds FTS5 keyword entries, source metadata, and ADA 002 vectors for individual benefit records. Re-run `make chat-index` after editing the HTML files or changing the embedding deployment; the API rejects a stale index. `GET http://127.0.0.1:8001/ready` checks the index, while `/health` checks only the process. The indexed source text stays on disk; the application does not need Qdrant or an orchestration framework.

For a question, retrieval filters records by health fund and tier, combines phrase/keyword/BM25 results with vector similarity, and ranks them with reciprocal rank fusion. GPT-4o returns claims with source IDs and exact evidence quotes using a strict JSON schema. The service checks those IDs and quotes against retrieved records and asks the model to verify that the claims are supported. Each answer shows `[1]`-style references followed by its own numbered source list with filenames, rows, and excerpts. The chat displays Hebrew and English messages in their natural reading direction. If evidence is insufficient, the chatbot says so. These checks reduce unsupported answers but cannot prove every medical or insurance claim correct; compare important answers with the original HTML source.

The API has no user session store. Gradio keeps the profile, conversation, and per-answer citations in the current tab's `sessionStorage` and sends the needed state with each turn. **New chat** removes that browser data. Intake history is kept in the browser transcript but not forwarded as Q&A context after confirmation. Separate browser tabs can talk to the API concurrently.

### Validation and errors

The profile gate requires a nine-digit Israeli ID with a valid checksum, age 0–120, a nine-digit HMO card number, and one of the three supported health funds and tiers. Invalid or incomplete details stay in the collection phase for correction. After the summary, the user must explicitly confirm; asking a benefits question does not count as confirmation. The assistant explains this before starting Q&A. Collection replies with stray foreign words or unsupported claims that details were saved are rewritten in the user's language before display. A direct Q&A call without a confirmed valid profile gets HTTP 409. Invalid request bodies get HTTP 422. Azure or grounding failures get HTTP 502; a missing or stale index gets HTTP 503. The UI shows an actionable message and the request ID when a turn fails, without discarding the current conversation.

`make chat-logs` tails `.run/chat-api.log` and `.run/chat-ui.log`. Chat API events are JSON lines with a timestamp, level, event, request ID, trace ID, phase, status, duration, and retrieval/model counts where relevant. OpenTelemetry spans are written as JSON records with trace and parent span IDs. Logs omit names, ID/card numbers, question text, and full answers. The request ID in a UI error can be used to find its API log and trace. The log files and index remain local under ignored `.run/`.

To compare retrieval methods on seven reviewed Hebrew/English examples, run `uv run python -m scripts.evaluate_chat_retrieval` after building the index. This reports hit@3 for exact, BM25, vector, and hybrid retrieval; it does not measure final answer accuracy.

## Project layout

```text
.
├── .streamlit/
│   └── config.toml                 Streamlit theme
├── assets/
│   └── kpmg-logo.svg              Local logo
├── scripts/
│   ├── dev_server.py               Start and stop local services
│   ├── chat_server.py              Start and stop the chat stack
│   ├── build_chat_index.py         Create SQLite search index
│   ├── evaluate_chat_retrieval.py  Compare retrieval methods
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
│   ├── medical_chat/
│   │   ├── api.py                  Stateless FastAPI chat endpoint
│   │   ├── kb.py                   HTML source parser
│   │   ├── index.py                SQLite keyword/vector index
│   │   ├── retrieval.py            Scoped hybrid search
│   │   ├── collection.py           LLM-led profile collection
│   │   ├── profile.py              Profile validation
│   │   ├── qa.py                   Grounded, cited answers
│   │   ├── telemetry.py            JSON logs and traces
│   │   └── ui.py                   Gradio's HTTP/state adapter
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
├── medical_chat_app.py              Gradio chat entry point
├── Makefile                         Local setup, run, and test commands
├── pyproject.toml
└── uv.lock
```

The phase 1 files support the extraction service and English-form evaluation. The six phase 2 HTML files feed the medical chatbot index. Selected files under `data/` are committed so reviewers can inspect the examples. Git still ignores any new files there, including `data/phase_1/output/`; add new examples deliberately. The prototype is kept for reference.

Run the tests with `uv run --all-extras python -m unittest discover -s tests -v`.
