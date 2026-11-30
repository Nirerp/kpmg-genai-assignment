.PHONY: help setup start stop restart status test chat-index

API_PORT ?= 8000
UI_PORT ?= 8501
RUN_DIR ?= .run

export KPMG_API_PORT := $(API_PORT)
export KPMG_UI_PORT := $(UI_PORT)
export KPMG_RUN_DIR := $(RUN_DIR)

help:
	@echo "make setup    Install the app and UI"
	@echo "make start    Start the API and Streamlit"
	@echo "make stop     Stop only services started by make start"
	@echo "make restart  Restart both managed services"
	@echo "make status   Show managed service URLs"
	@echo "make test     Run the test suite"
	@echo "make chat-index  Build the Part 2 medical-service search index"

setup:
	uv sync --locked --extra ui

start:
	uv run --extra ui python scripts/dev_server.py start

stop:
	python3 scripts/dev_server.py stop

restart: stop
	uv run --extra ui python scripts/dev_server.py start

status:
	python3 scripts/dev_server.py status

test:
	uv run --all-extras python -m unittest discover -s tests -v

chat-index:
	uv run python -m scripts.build_chat_index
