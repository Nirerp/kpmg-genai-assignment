.PHONY: help setup ocr ocr-start ocr-stop ocr-restart ocr-status ocr-logs test chat-index chat-start chat-stop chat-restart chat-status chat-logs

API_PORT ?= 8000
UI_PORT ?= 8501
RUN_DIR ?= .run
CHAT_API_PORT ?= 8001
CHAT_UI_PORT ?= 7860

export KPMG_API_PORT := $(API_PORT)
export KPMG_UI_PORT := $(UI_PORT)
export KPMG_RUN_DIR := $(RUN_DIR)
export KPMG_CHAT_API_PORT := $(CHAT_API_PORT)
export KPMG_CHAT_UI_PORT := $(CHAT_UI_PORT)

help:
	@echo "make setup    Install the app and UI"
	@echo "make ocr        Start Part 1 extraction (alias for ocr-start)"
	@echo "make ocr-start  Start the Part 1 API and Streamlit page"
	@echo "make ocr-stop   Stop only managed Part 1 services"
	@echo "make ocr-restart  Restart the managed Part 1 stack"
	@echo "make ocr-status   Show Part 1 service URLs"
	@echo "make ocr-logs     Tail Part 1 logs"
	@echo "make test     Run the test suite"
	@echo "make chat-index  Build the Part 2 medical-service search index"
	@echo "make chat-start  Start the medical-chat API and Gradio page"
	@echo "make chat-stop   Stop only managed medical-chat processes"
	@echo "make chat-restart  Restart the managed medical-chat stack"
	@echo "make chat-status   Show managed medical-chat URLs"
	@echo "make chat-logs     Tail chat logs and trace records"

setup:
	uv sync --locked --extra ui

ocr: ocr-start

ocr-start:
	uv run --extra ui python scripts/dev_server.py start

ocr-stop:
	python3 scripts/dev_server.py stop

ocr-restart: ocr-stop
	uv run --extra ui python scripts/dev_server.py start

ocr-status:
	python3 scripts/dev_server.py status

ocr-logs:
	@tail -n 50 $(RUN_DIR)/api.log $(RUN_DIR)/ui.log

test:
	uv run --all-extras python -m unittest discover -s tests -v

chat-index:
	uv run python -m scripts.build_chat_index

chat-start:
	uv run --extra ui python scripts/chat_server.py start

chat-stop:
	python3 scripts/chat_server.py stop

chat-restart: chat-stop
	uv run --extra ui python scripts/chat_server.py start

chat-status:
	python3 scripts/chat_server.py status

chat-logs:
	@tail -n 50 $(RUN_DIR)/chat-api.log $(RUN_DIR)/chat-ui.log
