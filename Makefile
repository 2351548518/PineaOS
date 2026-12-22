PYTHON ?= python3
.PHONY: check test arm64 host package bindings devices profile assets
check test arm64 host package bindings devices profile assets:
	$(PYTHON) -IB -X utf8 tools/pinea.py $@
