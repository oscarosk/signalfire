# Works on macOS/Linux and on Windows under Git Bash.
PYTHON ?= python3
VENV ?= .venv

ifeq ($(OS),Windows_NT)
VENV_BIN := $(VENV)/Scripts
else
VENV_BIN := $(VENV)/bin
endif

PY := $(VENV_BIN)/python
PIP := $(VENV_BIN)/pip

.PHONY: setup data bench serve web

setup:
	$(PYTHON) -m venv $(VENV)
	$(PIP) install -r requirements.txt
	cd web && npm install

data:
	bash scripts/get_data.sh

bench:
	$(PY) bench/run.py --split test --arms A,B,C,D

serve:
	$(PY) -m uvicorn signalfire.server:app --reload --port 8000

web:
	cd web && npm run dev
