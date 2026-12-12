# Agent Work Display as a Mac app. Needs the Xcode command line tools (swiftc) and curl.
#   make            build build/Agent Work Display.app (signed ad hoc: this Mac only)
#   make install    copy it to ~/Applications
#   make open       build and launch it
#   make check      build it, run the smoke test with its Python, start and quit it (CI runs it)
#   make notarize   sign with Developer ID, notarize, staple and zip it for other Macs
#   make upload     attach the notarized zip to the latest GitHub release (or TAG=vX.Y.Z)
#   make bump       raise the patch number in VERSION (PART=minor or PART=major)
#   make lock       refresh requirements-app.txt from ../../requirements.txt (needs uv)
# The app carries its own Python (python-build-standalone) with aiohttp, and a copy of
# the server from this repo. It builds for this Mac's architecture (arm64 or x86_64).

APP_NAME  := Agent Work Display
BUNDLE_ID := local.agent-work-display
REPO      := $(abspath $(CURDIR)/../..)
# The app's version is VERSION (bump it with make bump [PART=minor|major]); the build
# number is the repo's commit count.
VERSION   := $(shell tr -d '[:space:]' < VERSION)
BUILD_NUM := $(or $(shell git -C $(REPO) rev-list --count HEAD 2>/dev/null),0)
BUILD     := build
APP       := $(BUILD)/$(APP_NAME).app
# Make targets cannot contain spaces: the bundle is put together here, then copied to $(APP).
STAGE     := $(BUILD)/stage.app
SOURCES   := $(wildcard Sources/*.swift)
ICON_SVG  := $(REPO)/static/favicon.svg
SERVER_FILES := server.py origin.py ask.py awd.py AGENT_PROMPT.md

# The bundled Python. To upgrade, change the release and version, and both checksums
# (the sha256 of each install_only_stripped tarball, shown on the release page).
PY_RELEASE := 20261211
PY_VERSION := 3.12.16
PY_SHA256_aarch64 := 3bd0bed8be496ce15ab7cd4e6d0426a43d72c238c3e101a618f078b8204ce937
PY_SHA256_x86_64  := d09ad35535460dab4e0138ff7773c6d28694efa012898b5ae82d278e9d6f157d
PY_ARCH    := $(subst arm64,aarch64,$(shell uname -m))
PY_TARBALL := $(BUILD)/dl/cpython-$(PY_VERSION)+$(PY_RELEASE)-$(PY_ARCH).tar.gz
PY_URL     := https://github.com/astral-sh/python-build-standalone/releases/download/$(PY_RELEASE)/cpython-$(PY_VERSION)+$(PY_RELEASE)-$(PY_ARCH)-apple-darwin-install_only_stripped.tar.gz
PYTHON_DIR := $(BUILD)/python
PY_READY   := $(BUILD)/.python-$(PY_VERSION)-$(PY_ARCH)

.PHONY: all app install open check notarize upload bump lock clean

all: app

app: $(STAGE)/Contents/MacOS/AgentWorkDisplay $(STAGE)/Contents/Info.plist $(STAGE)/Contents/Resources/AppIcon.icns $(PY_READY)
	"$(MAKE)" -C $(REPO) vendor
	rm -rf "$(APP)"
	ditto $(STAGE) "$(APP)"
	ditto $(PYTHON_DIR) "$(APP)/Contents/Resources/python"
	mkdir -p "$(APP)/Contents/Resources/server"
	cd $(REPO) && cp $(SERVER_FILES) "$(CURDIR)/$(APP)/Contents/Resources/server/"
	ditto $(REPO)/static "$(APP)/Contents/Resources/server/static"
	find "$(APP)/Contents/Resources/server/static" -name '.*' -delete
	"$(APP)/Contents/Resources/python/bin/python3" -m compileall -q --invalidation-mode unchecked-hash "$(APP)/Contents/Resources/server"
	./sign.sh "$(APP)" -

# Unpack the pinned Python, drop what the server never uses (Tk, IDLE, headers, pip), and
# install the hash-locked packages into it. Byte code is compiled now: the bundle is
# read-only at run time.
$(PY_READY): $(PY_TARBALL) requirements-app.txt
	rm -rf $(PYTHON_DIR) $(BUILD)/.python-*
	tar -xzf $(PY_TARBALL) -C $(BUILD)
	cd $(PYTHON_DIR) && rm -rf include share lib/pkgconfig lib/itcl* lib/tcl* lib/tk* lib/thread* \
		lib/libtcl* lib/python3.12/config-3.12-darwin lib/python3.12/lib-dynload/_tkinter* \
		lib/python3.12/tkinter lib/python3.12/idlelib lib/python3.12/turtledemo lib/python3.12/lib2to3 \
		lib/python3.12/ensurepip bin/2to3* bin/idle* bin/pydoc* bin/python3*-config
	$(PYTHON_DIR)/bin/python3 -m pip install -q --no-cache-dir --disable-pip-version-check \
		--require-hashes --only-binary=:all: --no-deps -r requirements-app.txt
	rm -rf $(PYTHON_DIR)/lib/python3.12/site-packages/pip* $(PYTHON_DIR)/bin/pip*
	$(PYTHON_DIR)/bin/python3 -m compileall -q --invalidation-mode unchecked-hash $(PYTHON_DIR)/lib/python3.12/site-packages
	touch $@

$(PY_TARBALL):
	@mkdir -p $(@D)
	curl -sSfL -o $@.tmp $(PY_URL)
	@echo "$(PY_SHA256_$(PY_ARCH))  $@.tmp" | shasum -a 256 -c - >/dev/null \
		|| { rm -f $@.tmp; echo "Python $(PY_VERSION) $(PY_ARCH): checksum mismatch"; exit 1; }
	mv $@.tmp $@

PART ?= patch
bump:
	@awk -F. -v part=$(PART) '{ \
		if (part == "major") { $$1++; $$2 = 0; $$3 = 0 } \
		else if (part == "minor") { $$2++; $$3 = 0 } \
		else if (part == "patch") { $$3++ } \
		else { print "PART must be patch, minor or major" > "/dev/stderr"; exit 1 } \
		print $$1 "." $$2 "." $$3 }' VERSION > VERSION.tmp && mv VERSION.tmp VERSION || { rm -f VERSION.tmp; exit 1; }
	@echo "VERSION is now $$(cat VERSION)"

lock:
	uv pip compile -q --universal --generate-hashes --python-version 3.12 --no-header \
		$(REPO)/requirements.txt -o requirements-app.txt.tmp
	{ echo "# The bundled app's Python packages, hash-locked. From ../../requirements.txt: make lock"; \
		cat requirements-app.txt.tmp; } > requirements-app.txt && rm requirements-app.txt.tmp

$(STAGE)/Contents/MacOS/AgentWorkDisplay: $(SOURCES)
	@mkdir -p "$(@D)"
	swiftc -O -target $(shell uname -m)-apple-macos13.0 -o "$@" $(SOURCES)

$(STAGE)/Contents/Info.plist: Info.plist.in Makefile VERSION $(REPO)/.git/HEAD $(wildcard $(REPO)/.git/refs/heads/*)
	@mkdir -p "$(@D)"
	sed -e 's|@BUNDLE_ID@|$(BUNDLE_ID)|' -e 's|@VERSION@|$(VERSION)|' -e 's|@BUILD@|$(BUILD_NUM)|' $< > "$@"

# The icon is the page's favicon, rendered by Quick Look into the sizes an .icns needs.
$(STAGE)/Contents/Resources/AppIcon.icns: $(ICON_SVG)
	@mkdir -p "$(@D)" $(BUILD)/AppIcon.iconset $(BUILD)/icon
	qlmanage -t -s 1024 -o $(BUILD)/icon "$<" >/dev/null 2>&1
	@for s in 16 32 128 256 512; do \
		sips -z $$s $$s $(BUILD)/icon/favicon.svg.png --out $(BUILD)/AppIcon.iconset/icon_$${s}x$${s}.png >/dev/null; \
		sips -z $$((s*2)) $$((s*2)) $(BUILD)/icon/favicon.svg.png --out $(BUILD)/AppIcon.iconset/icon_$${s}x$${s}@2x.png >/dev/null; \
	done
	iconutil -c icns -o "$@" $(BUILD)/AppIcon.iconset

install: app
	@mkdir -p ~/Applications
	rm -rf ~/Applications/"$(APP_NAME).app"
	ditto "$(APP)" ~/Applications/"$(APP_NAME).app"
	@echo "Installed ~/Applications/$(APP_NAME).app"

open: app
	open "$(APP)"

check: app
	./check.sh "$(APP)"

# Notarizing reads .env (gitignored; KEY=value lines), or the same names from the command line:
#   SIGNING_IDENTITY  "Developer ID Application: …" (default: the first one in the keychain)
#   APPLE_ID, TEAM_ID, APP_PASSWORD  an app-specific password for notarytool
# Without APP_PASSWORD it uses notarytool credentials stored under NOTARY_PROFILE:
#   xcrun notarytool store-credentials awd-notary --apple-id <id> --team-id <team>
-include .env
SIGNING_IDENTITY ?= $(shell security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)
NOTARY_PROFILE   ?= awd-notary
NOTARY_AUTH       = $(if $(APP_PASSWORD),--apple-id "$(APPLE_ID)" --team-id "$(TEAM_ID)" --password "$(APP_PASSWORD)",--keychain-profile "$(NOTARY_PROFILE)")
ZIP               := $(BUILD)/AgentWorkDisplay_$(VERSION)+$(BUILD_NUM)-$(shell uname -m).zip

# Zips leave out extended attributes (--noextattr): stored as ._ files, they break the
# app's seal for anyone who unzips with a tool other than Finder ("app is damaged").
notarize: app
	@case "$(SIGNING_IDENTITY)" in "Developer ID Application:"*) ;; \
		*) echo "Notarizing needs a Developer ID Application identity (SIGNING_IDENTITY)"; exit 1;; esac
	./sign.sh "$(APP)" "$(SIGNING_IDENTITY)"
	rm -f $(BUILD)/submit.zip && ditto -c -k --norsrc --noextattr --noacl --keepParent "$(APP)" $(BUILD)/submit.zip
	@rm -f $(BUILD)/notary.plist; xcrun notarytool submit $(BUILD)/submit.zip $(NOTARY_AUTH) --wait \
		--output-format plist > $(BUILD)/notary.plist || true
	@status=$$(plutil -extract status raw -o - $(BUILD)/notary.plist 2>/dev/null); \
	if [ "$$status" != "Accepted" ]; then \
		echo "Notarization: $${status:-not submitted (see the notarytool error above)}"; \
		id=$$(plutil -extract id raw -o - $(BUILD)/notary.plist 2>/dev/null); \
		[ -n "$$id" ] && xcrun notarytool log "$$id" $(NOTARY_AUTH); \
		exit 1; fi
	xcrun stapler staple "$(APP)"
	spctl --assess --type execute --verbose "$(APP)"
	rm -f "$(ZIP)" && ditto -c -k --norsrc --noextattr --noacl --keepParent "$(APP)" "$(ZIP)"
	@echo "Notarized: $(ZIP)"

# The zip goes next to the server archive of a release built from the same server files.
GH  ?= gh
TAG ?= $(shell gh release view --json tagName --jq .tagName 2>/dev/null)
upload:
	@test -f "$(ZIP)" || { echo "No $(ZIP): run make notarize first"; exit 1; }
	@test -n "$(TAG)" || { echo "No release found: pass TAG=vX.Y.Z"; exit 1; }
	@changed=$$(git -C $(REPO) diff --name-only $(TAG) HEAD -- $(SERVER_FILES) static requirements.txt); \
	if [ -n "$$changed" ]; then echo "The server differs from $(TAG):"; echo "$$changed"; \
		echo "Upload to a release of this commit instead, or pass TAG=…"; exit 1; fi
	$(GH) release upload $(TAG) "$(ZIP)"

clean:
	rm -rf $(BUILD)
