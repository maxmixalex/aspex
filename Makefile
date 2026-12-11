PYTHON ?= python3
OUT ?= build/reproduced
STOCK ?=
PROFILE ?= native-qualification
RUNTIME_VERSION ?= $(shell $(PYTHON) -c 'from pathlib import Path; from tools.versions import project_versions; print(hex(project_versions(Path(".")).runtime_module))')
REVISION ?= 19148

.PHONY: all build test test-catalog format check-format lint
all: build

build:
	$(PYTHON) reproduce.py --out "$(OUT)" --revision "$(REVISION)" --profile "$(PROFILE)" $(if $(filter native-qualification,$(PROFILE)),--runtime-version "$(RUNTIME_VERSION)") $(if $(STOCK),--stock "$(STOCK)")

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
