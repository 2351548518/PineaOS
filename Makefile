PYTHON ?= python3
.PHONY: check format test arm64 host package bindings devices profile assets
check format test arm64 host package bindings devices profile assets:
	$(PYTHON) -IB -X utf8 tools/pinea.py $@
