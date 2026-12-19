PYTHON ?= python3.11
VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

.PHONY: setup data bench serve web

setup:
	$(PYTHON) -m venv $(VENV)
	$(PIP) install -r requirements.txt
	cd web && npm install

data:
	bash scripts/get_data.sh

bench:
	$(PY) bench/run.py --split test --arms A,B,C

serve:
	$(PY) -m uvicorn server:app --reload --port 8000

web:
	cd web && npm run dev
