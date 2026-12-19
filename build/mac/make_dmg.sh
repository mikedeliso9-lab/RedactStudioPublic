#!/bin/bash
# Put RedactStudio.app into a disk image (.dmg) people open and drag to Applications. macOS only (hdiutil).
# WRITTEN ON WINDOWS, NOT YET RUN ON A MAC: docs/BUILDING-MAC.md.
#
# Run:  build/mac/make_dmg.sh <RedactStudio.app> <out.dmg> [volume name]
# The image holds the app, a link to /Applications, README.txt and THIRD-PARTY-NOTICES.txt. Nothing is signed.
# hdiutil writes no file names or user names of yours into the image: only what is in the staging folder.
set -euo pipefail

APP="${1:?usage: make_dmg.sh <RedactStudio.app> <out.dmg> [volume name]}"
APP="${APP%/}"  # a trailing slash (Finder or tab completion) would make the copied name empty
OUT="${2:?usage: make_dmg.sh <RedactStudio.app> <out.dmg> [volume name]}"
VOLUME="${3:-RedactStudio}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

if [[ "$(uname)" != "Darwin" ]]; then
    echo "make_dmg.sh runs on macOS only." >&2
    exit 1
fi
if [[ ! -d "$APP" || "$APP" != *.app ]]; then
    echo "Not an app: $APP" >&2
    exit 1
fi

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/redactstudio-dmg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

# ditto keeps the app exactly as built (links inside frameworks, the ad-hoc signature)
ditto "$APP" "$STAGE/$(basename "$APP")"
ln -s /Applications "$STAGE/Applications"
cp "$ROOT/README.txt" "$STAGE/README.txt"
cp "$ROOT/THIRD-PARTY-NOTICES.txt" "$STAGE/THIRD-PARTY-NOTICES.txt"
# No hidden Finder files from this Mac in the image
find "$STAGE" -name .DS_Store -delete

rm -f "$OUT"
# ULFO: lzfse compression (macOS 10.11 and later; the app needs macOS 14)
hdiutil create -volname "$VOLUME" -srcfolder "$STAGE" -fs HFS+ -format ULFO -ov "$OUT" >/dev/null
hdiutil verify "$OUT" >/dev/null
echo "$OUT: $(du -h "$OUT" | cut -f1)"
