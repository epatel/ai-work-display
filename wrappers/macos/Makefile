# Agent Work Display as a Mac app. Needs the Xcode command line tools (swiftc).
#   make            build build/Agent Work Display.app (signed ad hoc: this Mac only)
#   make install    copy it to ~/Applications
#   make open       build and launch it
#   make notarize   sign with Developer ID, notarize, staple and zip it for other Macs
# The app runs server.py from this repo (path built in), so rebuild after moving the
# repo, or: defaults write local.agent-work-display repo /new/path. A copy on a Mac
# without that path asks for the folder on first launch.

APP_NAME  := Agent Work Display
BUNDLE_ID := local.agent-work-display
REPO      := $(abspath $(CURDIR)/../..)
VERSION   := $(shell git -C $(REPO) describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')
BUILD_NUM := $(shell git -C $(REPO) rev-list --count HEAD 2>/dev/null)
BUILD     := build
APP       := $(BUILD)/$(APP_NAME).app
# Make targets cannot contain spaces: the bundle is put together here, then copied to $(APP).
STAGE     := $(BUILD)/stage.app
SOURCES   := $(wildcard Sources/*.swift)
ICON_SVG  := $(REPO)/static/favicon.svg

.PHONY: all app install open notarize clean

all: app

app: $(STAGE)/Contents/MacOS/AgentWorkDisplay $(STAGE)/Contents/Info.plist $(STAGE)/Contents/Resources/AppIcon.icns
	rm -rf "$(APP)"
	cp -R $(STAGE) "$(APP)"
	codesign --force --sign - "$(APP)"

$(STAGE)/Contents/MacOS/AgentWorkDisplay: $(SOURCES)
	@mkdir -p "$(@D)"
	swiftc -O -target $(shell uname -m)-apple-macos13.0 -o "$@" $(SOURCES)

$(STAGE)/Contents/Info.plist: Info.plist.in Makefile
	@mkdir -p "$(@D)"
	sed -e 's|@BUNDLE_ID@|$(BUNDLE_ID)|' -e 's|@VERSION@|$(or $(VERSION),0)|' -e 's|@BUILD@|$(or $(BUILD_NUM),0)|' -e 's|@REPO@|$(REPO)|' $< > "$@"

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
	cp -R "$(APP)" ~/Applications/
	@echo "Installed ~/Applications/$(APP_NAME).app"

open: app
	open "$(APP)"

# Notarizing reads .env (gitignored; KEY=value lines), or the same names from the command line:
#   SIGNING_IDENTITY  "Developer ID Application: …" (default: the first one in the keychain)
#   APPLE_ID, TEAM_ID, APP_PASSWORD  an app-specific password for notarytool
# Without APP_PASSWORD it uses notarytool credentials stored under NOTARY_PROFILE:
#   xcrun notarytool store-credentials awd-notary --apple-id <id> --team-id <team>
-include .env
SIGNING_IDENTITY ?= $(shell security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)
NOTARY_PROFILE   ?= awd-notary
NOTARY_AUTH       = $(if $(APP_PASSWORD),--apple-id "$(APPLE_ID)" --team-id "$(TEAM_ID)" --password "$(APP_PASSWORD)",--keychain-profile "$(NOTARY_PROFILE)")
ZIP               := $(BUILD)/AgentWorkDisplay-$(or $(VERSION),0).zip

notarize: app
	@case "$(SIGNING_IDENTITY)" in "Developer ID Application:"*) ;; \
		*) echo "Notarizing needs a Developer ID Application identity (SIGNING_IDENTITY)"; exit 1;; esac
	codesign --force --options runtime --timestamp --sign "$(SIGNING_IDENTITY)" "$(APP)"
	codesign --verify --strict --deep "$(APP)"
	rm -f $(BUILD)/submit.zip && ditto -c -k --keepParent "$(APP)" $(BUILD)/submit.zip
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
	rm -f "$(ZIP)" && ditto -c -k --keepParent "$(APP)" "$(ZIP)"
	@echo "Notarized: $(ZIP)"

clean:
	rm -rf $(BUILD)
