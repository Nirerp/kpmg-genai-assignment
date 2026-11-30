# KPMG home assignment: useful information

Updated: 2026-11-30. Record findings here without credentials or personal form values.

## Current status

- Part 1 runs as a Streamlit UI backed by a FastAPI microservice: PDF/JPG upload → Azure Document Intelligence `prebuilt-layout` OCR → Azure OpenAI structured extraction → the required English-keyed JSON.
- The latest development extraction is `data/training/283_ex1.extracted.json`. It has all 35 required string fields: 30 filled and 5 empty. All values match the **draft** manual reference, including `"signature": ""`. The ID still has a checksum warning.
- The first untouched test run used `data/test/283_ex2.pdf`; its output is `data/test/283_ex2.extracted.json`. It has the valid 35-field structure, but no reviewed reference exists yet, so its field accuracy is unknown.
- Twenty-five local tests pass. A real PDF sent through the FastAPI endpoint returned HTTP 200 and all 35 values matched the corrected development reference. The earlier direct Streamlit prototype remains in `prototypes/`; `streamlit_app.py` is the current UI.
- Two fictional English-filled forms and their references are generated locally under ignored `data/synthetic/`. Both matched all 35 reference fields in the latest live run; see finding 12 for limits.

## Assignment constraints and files

- The brief requires Document Intelligence OCR, Azure OpenAI field extraction, Hebrew and English handling, `""` for absent or unextractable fields, a PDF/JPG UI, and validation.
- Use the official `azure-ai-documentintelligence` and `openai` (`AzureOpenAI`) Python packages. Do not use LangChain or another LLM orchestration framework. Azure MCP is a development tool, not a runtime dependency.
- The assignment contact confirmed that custom Document Intelligence training is unnecessary; the prebuilt model and Azure OpenAI deployments already exist.
- `src/kpmg/form_extraction/field_aliases.json` maps English JSON paths to Hebrew labels. `data/training/283_ex1.pdf` is the development example. `data/training/283_ex1.reference.json` is a **draft** manual reference, with uncertainties described in `283_ex1.review.md`.
- `283_ex2.pdf` has now had one inference-only test run; its output has not been used to change the prompt. `283_ex3.pdf` remains untouched. All PDFs and references under `data/` are ignored by Git.

## Findings and decisions

### 1. Azure Studio access error

- **Problem:** The Studio wizard returned 403 errors while trying to create a resource group and Foundry resource.
- **What happened:** It tried to use `document_ai`, while the deployed resources are in `RG-AI-Candidates` under subscription `GO-SM-KCLOUDIL`.
- **How we fixed it:** Used the existing resources through official SDKs. Document Intelligence is `docintel-ai-candidates` at `https://swedencentral.api.cognitive.microsoft.com/`; AI services is `Foundry-AI-Candidates` at `https://foundry-ai-candidates.cognitiveservices.azure.com/`. The `gpt-4o` deployment works with structured JSON output.
- **Notes:** Keys are stored only in the ignored, permission-restricted `.env`. Never print or commit them. No new resource or custom model was needed.

### 2. First OCR probe and selection marks

- **Problem:** We needed evidence that Layout could read the filled form and checkboxes.
- **What happened:** A page-1 probe returned 90 lines, 254 words, and 14 selection marks, 3 selected. An initial local summary incorrectly said zero marks because it counted enum values incorrectly.
- **How we fixed it:** Inspected the raw SDK result and actual mark states. The page-1 result is saved locally at `/tmp/kpmg-ex1-layout.json`.
- **Notes:** The temporary OCR file is not a repository artifact. The application analyzes all pages.

### 3. Extra digit beside the ID

- **Problem:** The first extraction included a tenth digit in `idNumber`.
- **What happened:** A crop showed nine main ID cells and a separate digit to their right. The printed `ס״ב` label is over the ninth main cell. The nine main-cell digits fail the standard Israeli ID checksum, so checksum validity alone cannot decide what was printed.
- **How we fixed it:** The reference transcribes the nine main cells. The prompt excludes the nearby tenth digit. Validation warns about length or checksum failure without changing the extracted value.
- **Notes:** The current extraction matches the visible nine-cell reference but still triggers a checksum warning. Do not silently replace a visible digit to make the checksum pass.

### 4. Gender checkbox was briefly misread

- **Problem:** An early two-page extraction disagreed with the draft reference on `gender`.
- **What happened:** OCR included both printed labels; the selected checkbox was beside the male label.
- **How we fixed it:** Clarified the prompt to use the label on the same row next to the selected box and ignore unselected printed options.
- **Notes:** A repeat two-page run matched the draft reference. Check checkbox placement on holdout forms.

### 5. Smeared first mobile digit

- **Problem:** Ordinary Layout OCR read the first mobile digit as `6`, although visual inspection showed `0`.
- **What happened:** Azure OpenAI copied the OCR text faithfully. The same smear may recur on this form.
- **How we fixed it:** Tested Document Intelligence's `OCR_HIGH_RESOLUTION` add-on, which read the correct digit. The upload pipeline now enables it with `prebuilt-layout` on every page. Validation warns if a non-empty domestic mobile number is not 10 digits beginning `05`, ignoring spaces and hyphens.
- **Notes:** The app does not silently change `6` to `0`. International `+972` format needs separate normalization; a prefix cannot recover an incomplete number. If OCR stays ambiguous, inspect the source image or request manual review. The current development extraction matches the draft mobile reference.

### 6. Printed sign-here X was mistaken for a signature

- **Problem:** The first reference and extraction incorrectly set `signature` to `"present"`.
- **What happened:** OCR combined the printed `חתימה` label and nearby `X` as `חתימהX`. The unfilled `283_raw.pdf` contains the same `X`; the signature line in `283_ex1.pdf` is blank. The filled `שם המבקש` name is a separate field.
- **How we fixed it:** Set `signature` to `""` in the reference. The prompt ignores the printed sign-here marker and applicant name; `"present"` requires an applicant-added mark on the signature line. A fresh full-document run returned `""` and the saved extraction was updated.
- **Notes:** **For this template, the printed X no longer causes a false `"present"`; this was verified on both `283_ex1.pdf` and the unfilled `283_raw.pdf`.** A full run on the unfilled template returned `signature: ""` and all 35 fields empty. A prompt alone cannot guarantee correct detection on every unseen scan, especially a faint or unusual signature. Compare the signature region to the blank template or have a person review it when signature status matters.

### 7. Exact JSON, empty fields, and accuracy checks

- **Problem:** A valid JSON structure does not establish accurate values, and unfilled fields must remain `""`.
- **What happened:** The brief specifies 35 string-valued leaf fields with exact English keys. Some printed fields are unfilled; an isolated `0` in the landline area is not a complete number.
- **How we fixed it:** Azure OpenAI uses strict JSON Schema; `normalize_output` fills missing keys with `""` and drops extras. `validate_output` checks keys and types, counts filled/empty values, reports ID/mobile warnings, and optionally compares all fields to a reviewed reference.
- **Notes:** The current extraction has 5 empty fields: `/address/poBox`, `/landlinePhone`, `/signature`, `/medicalInstitutionFields/natureOfAccident`, and `/medicalInstitutionFields/medicalDiagnoses`. All 35 values match the corrected **draft** reference. The clinic receipt date predates the injury date; the reference preserves what is printed.

### 8. UI and evaluation coverage

- **Problem:** The assignment needs an upload interface and a defensible accuracy estimate.
- **What happened:** Early comparisons changed as OCR, checkbox interpretation, and the draft reference were corrected. One development form cannot establish general accuracy.
- **How we fixed it:** The direct Streamlit prototype was moved to `prototypes/streamlit_direct.py`. The FastAPI service accepts PDF/JPG, calls both Azure services, and returns the exact JSON body. The current Streamlit UI calls that service. Local tests cover the HTTP boundary, normalization, comparison, warnings, upload checks, and UI flow. Run filled test forms without tuning on them and create reviewed references before measuring accuracy.
- **Notes:** Hebrew and two synthetic English-filled forms have been exercised. The user manually confirmed the current Streamlit upload flow with `283_ex2.pdf`. Report OCR errors separately from mapping errors and state the small sample size.

### 9. First held-out form run

- **Problem:** We needed an output JSON for a supplied test form without using it to tune extraction.
- **What happened:** `data/test/283_ex2.pdf` was processed with the existing high-resolution Layout and Azure OpenAI pipeline. It has two pages. The result has 29 filled fields and 6 empty fields; the empty paths are `/address/entrance`, `/address/poBox`, `/jobType`, `/signature`, `/medicalInstitutionFields/natureOfAccident`, and `/medicalInstitutionFields/medicalDiagnoses`.
- **How we fixed it:** Saved `data/test/283_ex2.extracted.json` with restricted file permissions and checked the exact nested schema and string types. No extraction prompt or rule was changed based on this test form.
- **Notes:** The ID checksum warning appeared. This is an inference output, not an accuracy score: the empty values and signature status still need comparison with the source or a reviewed reference. `283_ex3.pdf` remains untouched.

### 10. PDF-to-JSON microservice structure

- **Problem:** OCR, Azure OpenAI extraction, upload handling, and an early Streamlit UI were coupled at the repository root. We needed a stable backend interface before building the final UI.
- **What happened:** The existing direct UI called both Azure services itself. The assignment's required output is the exact nested JSON, so adding an API wrapper around the fields would change the contract.
- **How we fixed it:** Moved the extraction code into `src/kpmg/form_extraction/`: `ocr.py` for Document Intelligence, `fields.py` for Azure OpenAI and validation, `pipeline.py` for orchestration/configuration, and `api.py` for FastAPI. Moved the JSON template and aliases into the package so they ship with it. `POST /v1/extractions` accepts a multipart `file` and returns the fields directly; `GET /health` does not require Azure. Preserved the old UI in `prototypes/streamlit_direct.py` and made Streamlit an optional dependency.
- **Notes:** The endpoint rejects invalid PDF/JPG content before Azure calls and limits uploads to 20 MiB. A real request over a running Uvicorn server with `283_ex1.pdf` returned HTTP 200, a valid 35-field schema, five empty values, zero differences from the corrected **draft** reference, and the known ID checksum warning. The current Streamlit UI uses this service; it has not been deployed.

### 11. OCR response boundary cases

- **Problem:** A valid Azure page may omit optional dimensions, and a large OCR result can be too long for one Azure OpenAI request despite the PDF being under the byte-size limit.
- **What happened:** Review found direct `width`/`height` indexing and unbounded duplication of OCR content plus line positions in the model input.
- **How we fixed it:** Page dimensions now use optional access. The serialized field-alias and OCR evidence payload is limited to 50,000 characters before the model call; the API returns HTTP 413 with a clear message if it is larger.
- **Notes:** This is a conservative request-size guard, not token counting or document batching. Typical two-page assignment forms pass. Longer documents need a page-batching and merge design if they become part of the requirements.

### 12. English-filled synthetic forms and checkbox geometry

- **Problem:** Hebrew-filled examples worked, but we lacked evidence that English text filled into the same form would map correctly. The right-to-left checkbox rows were also prone to selecting an adjacent option.
- **What happened:** We generated two two-page fictional forms from the supplied blank PDF: one mostly filled and one intentionally sparse. The first live run gave valid schemas but only 30/35 and 34/35 exact reference matches. The initially drawn phone strings crossed cell lines and OCR misread digits. After placing each digit inside its cell and correcting the sparse accident-location reference to the full printed label, the baseline was 33/35 and 35/35. The full form still misread gender and health-fund choices. Document Intelligence correctly detected the selected marks; the nearest printed option was consistently to the left of each selected box in page coordinates.
- **How we fixed it:** `scripts/generate_english_forms.py` now places fictional English values and checkbox marks on the blank form and writes exact JSON references to `data/synthetic/`. `compact_layout` adds geometric `selectedLabels` evidence for selected boxes; the prompt uses it for checkbox fields. `scripts/evaluate_english_forms.py` runs both forms through the local API and compares all 35 fields. Two consecutive live evaluations matched 35/35 for both synthetic forms, with valid schemas and no format warnings. A regression run of the Hebrew development form also matched its 35-field draft reference; its known ID checksum warning remained.
- **Notes:** These are digitally typed English values on the original Hebrew-labeled template, not English handwriting or a different form layout. They verify this controlled case only; they do not establish population accuracy. Files under `data/synthetic/` are ignored by Git. Recreate them with `uv run python -m scripts.generate_english_forms`; start the API and run `uv run python -m scripts.evaluate_english_forms` to repeat the live check.

## Next steps

Review the `283_ex2.pdf` output and make a reference if an accuracy score is needed. Then run `283_ex3.pdf` without tuning on either test form. Test handwritten English separately if available. Record each new finding with **Problem**, **What happened**, **How we fixed it**, and **Notes**.
