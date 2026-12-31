# make install    build Stow.app and put it in /Applications (APPDIR=~/Applications for another place)

APPDIR  ?= /Applications
BLOOD   ?= blood

ID      := local.stow
VERSION := $(shell sed -n 's/^ *version: "\(.*\)"/\1/p' package.blood)
SOURCES := package.blood package.lock $(shell find src native -type f -not -name '.*')
APP     := build/Stow.app
# zsh hands over APPDIR=~/... with the ~ as it is.
DIR     := $(patsubst ~/%,$(HOME)/%,$(APPDIR))
DEST    := $(DIR)/Stow.app

.PHONY: all run install uninstall test clean

all: $(APP)/Contents/_CodeSignature/CodeResources

# The signature is written last, so it stands for a finished app.
$(APP)/Contents/_CodeSignature/CodeResources: $(SOURCES) tools/Info.plist build/Stow.icns Makefile
	rm -rf "$(APP)"
	mkdir -p "$(APP)/Contents/MacOS" "$(APP)/Contents/Resources"
	cp build/Stow.icns "$(APP)/Contents/Resources/Stow.icns"
	$(BLOOD) build stow.main --release -o "$(APP)/Contents/MacOS/Stow"
	sed -e 's/@ID@/$(ID)/' -e 's/@VERSION@/$(VERSION)/' tools/Info.plist > "$(APP)/Contents/Info.plist"
	codesign --force --sign - "$(APP)"

# No 16 and 32 pixel pictures: macOS 27 puts a grey frame around those, and shrinks the others well.
build/Stow.icns: tools/icon.svg Makefile
	rm -rf build/Stow.iconset
	mkdir -p build/Stow.iconset
	for f in 64:32x32@2x 128:128x128 256:128x128@2x 256:256x256 512:256x256@2x 512:512x512 1024:512x512@2x; do \
		sips -s format png -z $${f%%:*} $${f%%:*} $< --out build/Stow.iconset/icon_$${f#*:}.png || exit 1; \
	done > /dev/null
	iconutil -c icns build/Stow.iconset -o $@

run: all
	open "$(APP)"

# Copied beside the old app first, so a failed copy leaves that one in place.
install: all
	@if [ -e "$(DEST)" ] && [ "$$(defaults read "$(DEST)/Contents/Info" CFBundleIdentifier 2>/dev/null)" != "$(ID)" ]; then \
		echo "$(DEST) is a different app. Choose another place with APPDIR=..."; exit 1; fi
	@mkdir -p "$(DIR)"
	@rm -rf "$(DEST).new"
	ditto "$(APP)" "$(DEST).new"
	@rm -rf "$(DEST)"
	@mv "$(DEST).new" "$(DEST)"
	@echo "Installed $(DEST)"
	@if pgrep -qf "^$(DEST)/Contents/MacOS/Stow"; then echo "Stow is open: quit and reopen it to use this version."; fi
	@[ -e /opt/homebrew/opt/curl ] || [ -e /usr/local/opt/curl ] || echo "SFTP needs Homebrew's curl: brew install curl"

# Sites, known hosts and passwords stay.
uninstall:
	@if [ ! -e "$(DEST)" ]; then echo "$(DEST) is not installed"; \
	elif [ "$$(defaults read "$(DEST)/Contents/Info" CFBundleIdentifier 2>/dev/null)" != "$(ID)" ]; then \
		echo "$(DEST) is a different app, so it stays"; exit 1; \
	else rm -rf "$(DEST)" && echo "Removed $(DEST)"; fi

test:
	$(BLOOD) test

clean:
	rm -rf build
