# KPMG home assignment instructions

- Follow the requirements in the local assignment brief at `assignment/Home-Assignment-GenAI-KPMG-caf77ef40ad902ea29f5a1005ea5a70cface6259/readme.md`.
- For Azure OpenAI calls in the submitted application, use the official Python `openai` package with `AzureOpenAI` or `AsyncAzureOpenAI`. For OCR, use the official `azure-ai-documentintelligence` SDK.
- Do not use LangChain, LlamaIndex, Semantic Kernel, or another LLM orchestration framework in the application. The UI and web frameworks explicitly permitted by the assignment, such as Streamlit, Gradio, FastAPI, and Flask, are allowed.
- Azure MCP is a development tool for inspecting resources; do not make it a runtime dependency of the submitted application.
- Keep Azure credentials and other secrets in local environment variables. Never commit them.

## Branch, PR, and review workflow

- Start every change from the latest `main` on a descriptive branch such as `feat/streamlit-api-client`, `fix/mobile-ocr`, or `chore/ci-setup`. Do not commit or push directly to `main`.
- Keep each PR focused and at most 600 changed lines (added plus removed). Aim for roughly 200–600 lines when the change warrants it; smaller coherent PRs are fine. Split larger work before opening a PR, including large generated changes.
- Run relevant local tests before committing. Push the branch and open a PR with **Summary**, **Why**, **Tests**, and **Risks**; include screenshots for UI changes.
- Before merging, use the `requesting-code-review` skill with an independent reviewer on the branch diff against `main`. Review for both requirement coverage and code defects, verify findings against the changed files, and resolve critical or important issues. If that skill is unavailable, obtain an equivalent independent review.
- Merge only through a PR after all required CI checks pass and review findings are resolved. If GitHub cannot enforce branch protection, check the CI status manually and do not merge while it is pending, failed, or cancelled. Squash-merge and delete the feature branch, then update local `main` before starting the next branch.
- Never add `.env`, `assignment/`, `data/`, `useful_information.md`, or generated private form outputs to a PR. Keep `useful_information.md` only on the local machine, outside Git history.
