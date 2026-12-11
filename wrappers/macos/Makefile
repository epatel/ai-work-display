# Agent Work Display as a Mac app. Needs the Xcode command line tools (swiftc).
#   make            build build/Agent Work Display.app
#   make install    copy it to ~/Applications
#   make open       build and launch it
# The app runs server.py from this repo (path baked in at build time), so rebuild
# after moving the repo, or: defaults write $(BUNDLE_ID) repo /new/path

APP_NAME  := Agent Work Display
BUNDLE_ID := local.agent-work-display
REPO      := $(abspath $(CURDIR)/../..)
VERSION   := $(shell git -C $(REPO) describe --tags --always 2>/dev/null | sed 's/^v//' || echo 0)
BUILD     := build
APP       := $(BUILD)/$(APP_NAME).app
# Make targets cannot contain spaces: the bundle is put together here, then copied to $(APP).
STAGE     := $(BUILD)/stage.app
SOURCES   := $(wildcard Sources/*.swift)
ICON_SVG  := $(REPO)/static/favicon.svg

.PHONY: all app install open clean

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
	sed -e 's|@BUNDLE_ID@|$(BUNDLE_ID)|' -e 's|@VERSION@|$(VERSION)|g' -e 's|@REPO@|$(REPO)|' $< > "$@"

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

clean:
	rm -rf $(BUILD)
