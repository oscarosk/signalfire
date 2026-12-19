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

# Node is not always on PATH; fall back to a bundled install if one is present.
NODE_FALLBACK := $(HOME)/.local/share/nexus/node
export PATH := $(if $(shell command -v node 2>/dev/null),,$(if $(wildcard $(NODE_FALLBACK)/node.exe),$(NODE_FALLBACK):))$(PATH)

.PHONY: setup data bench replay web-build demo serve web

setup:
	$(PYTHON) -m venv $(VENV)
	$(PIP) install -r requirements.txt
	cd web && npm install

data:
	bash scripts/get_data.sh

bench:
	$(PY) bench/run.py --split test --arms A,B,C,D
	$(PY) scripts/make_replay.py

replay:
	$(PY) scripts/make_replay.py

web-build:
	cd web && npm install --no-audit --no-fund && npm run build

# Build the frontend and serve everything (API + SSE + built UI) in cached mode.
demo: replay web-build
	$(PY) -m uvicorn signalfire.server:app --host 127.0.0.1 --port 8000

serve:
	$(PY) -m uvicorn signalfire.server:app --reload --port 8000

web:
	cd web && npm run dev
