VENV := .venv
PY := $(VENV)/bin/python
PORT ?= 8765
HOST ?= 127.0.0.1

# Mermaid (diagrams on the page) is downloaded once, not committed. To upgrade, change
# both lines: the checksum is the sha256 of dist/mermaid.min.js for that version.
MERMAID_VERSION := 11.17.2
MERMAID_SHA256 := 581ed7d74bd9048d0e3a91363927d72ef22942d7722546b27f7cc29e35390eb8
VENDOR := static/vendor
MERMAID_STAMP := $(VENDOR)/.mermaid-$(MERMAID_VERSION)

.PHONY: run setup vendor ask-setup demo check ci-locks clean

run: setup
	$(PY) server.py --host $(HOST) --port $(PORT)

setup: $(VENV)/.installed vendor

vendor: $(MERMAID_STAMP)

$(MERMAID_STAMP):
	@mkdir -p $(VENDOR)
	curl -sSfL -o $(VENDOR)/mermaid.min.js.tmp https://cdn.jsdelivr.net/npm/mermaid@$(MERMAID_VERSION)/dist/mermaid.min.js
	@echo "$(MERMAID_SHA256)  $(VENDOR)/mermaid.min.js.tmp" | shasum -a 256 -c - >/dev/null \
		|| { rm -f $(VENDOR)/mermaid.min.js.tmp; echo "mermaid $(MERMAID_VERSION): checksum mismatch, not installed"; exit 1; }
	mv $(VENDOR)/mermaid.min.js.tmp $(VENDOR)/mermaid.min.js
	@rm -f $(VENDOR)/.mermaid-*
	@touch $@

# The workflows install from hash-locked files (OpenSSF Scorecard: Pinned-Dependencies).
# Regenerate them after changing a .in file; needs uv.
ci-locks:
	cd .github/requirements && for f in ci audit health; do \
		uv pip compile -q --universal --generate-hashes --python-version 3.11 $$f.in -o $$f.txt; done

# The smoke test: a throwaway server driven through awd.py (CI runs it too).
check: $(VENV)/.installed
	$(PY) tests/smoke.py

$(VENV)/.installed: requirements.txt
	python3 -m venv $(VENV)
	$(PY) -m pip install -q -r requirements.txt
	touch $@

# Optional: "Ask Claude about the progress" on the page. Installs the Claude Agent SDK
# into the venv; it runs its bundled Claude Code with this machine's own login or key.
ask-setup: $(VENV)/.ask-installed

$(VENV)/.ask-installed: requirements-ask.txt $(VENV)/.installed
	$(PY) -m pip install -q -r requirements-ask.txt
	touch $@

demo:
	AWD_URL=http://127.0.0.1:$(PORT) ./demo.sh

clean:
	rm -rf $(VENV) data $(VENDOR)

.PHONY: tools tools_update

tools:
	@command -v ast >/dev/null || { echo "ast is not installed: see https://epatel.github.io/ai-setup-tool/"; exit 1; }
	ast status

tools_update:
	@command -v ast >/dev/null || { echo "ast is not installed: see https://epatel.github.io/ai-setup-tool/"; exit 1; }
	ast update
	git diff --stat
