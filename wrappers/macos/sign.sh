#!/bin/sh
# Sign the app and every Mach-O file inside it (the bundled Python, its libraries and
# extension modules), innermost first, then the app itself.
#   sign.sh <app> -                       ad hoc, for this Mac
#   sign.sh <app> "Developer ID …"        hardened runtime + timestamp, for notarizing
set -eu
app=$1
identity=$2
if [ "$identity" = "-" ]; then
    flags="--force --sign -"
else
    flags="--force --options runtime --timestamp --sign"
fi

sign() {
    if [ "$identity" = "-" ]; then codesign $flags "$1"; else codesign $flags "$identity" "$1"; fi
}

# Regular files only (symlinks such as bin/python3 point at signed files), deepest first.
find "$app/Contents/Resources" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) |
    awk '{ print gsub("/", "/"), $0 }' | sort -rn | cut -d' ' -f2- |
    while IFS= read -r f; do
        if file -b "$f" | grep -q '^Mach-O'; then sign "$f" 2>&1 | grep -v 'replacing existing signature' || true; fi
    done
sign "$app" 2>&1 | grep -v 'replacing existing signature' || true
codesign --verify --strict --deep "$app"
