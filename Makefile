PYTHON ?= python3
OUT ?= build/reproduced
STOCK ?=

.PHONY: all build test test-catalog format check-format lint
all: build

build:
	$(PYTHON) reproduce.py --out "$(OUT)" $(if $(STOCK),--stock "$(STOCK)")

test:
	$(PYTHON) -m unittest discover -s tests -v
	$(PYTHON) -m unittest discover -s emulator/tests -v

test-catalog:
	$(PYTHON) catalog/tests/check_alias_sync.py --out build/catalog-checks

format:
	$(PYTHON) tools/format_sources.py --write

check-format:
	$(PYTHON) tools/format_sources.py

lint:
	ruff check .
