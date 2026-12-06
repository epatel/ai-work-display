VENV := .venv
PY := $(VENV)/bin/python

.PHONY: run setup demo clean

run: setup
	$(PY) server.py

setup: $(VENV)/.installed

$(VENV)/.installed: requirements.txt
	python3 -m venv $(VENV)
	$(PY) -m pip install -q -r requirements.txt
	touch $@

demo:
	./demo.sh

clean:
	rm -rf $(VENV) data

.PHONY: tools tools_update

tools:
	@command -v ast >/dev/null || { echo "ast is not installed: see https://epatel.github.io/ai-setup-tool/"; exit 1; }
	ast status

tools_update:
	@command -v ast >/dev/null || { echo "ast is not installed: see https://epatel.github.io/ai-setup-tool/"; exit 1; }
	ast update
	git diff --stat
