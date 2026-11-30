# KPMG home assignment instructions

- Follow the requirements in the local assignment brief at `assignment/Home-Assignment-GenAI-KPMG-caf77ef40ad902ea29f5a1005ea5a70cface6259/readme.md`.
- For Azure OpenAI calls in the submitted application, use the official Python `openai` package with `AzureOpenAI` or `AsyncAzureOpenAI`. For OCR, use the official `azure-ai-documentintelligence` SDK.
- Do not use LangChain, LlamaIndex, Semantic Kernel, or another LLM orchestration framework in the application. The UI and web frameworks explicitly permitted by the assignment, such as Streamlit, Gradio, FastAPI, and Flask, are allowed.
- Azure MCP is a development tool for inspecting resources; do not make it a runtime dependency of the submitted application.
- Keep Azure credentials and other secrets in local environment variables. Never commit them.
