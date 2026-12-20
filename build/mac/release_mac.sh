#!/bin/bash
# Make a macOS release on a Mac with Apple silicon: check the speech model, run the tests, build RedactStudio.app
# twice (with and without captions), put each in a .dmg, and write dist/release-mac/ with the two images, the
# FFmpeg source archive, SHA256SUMS.txt and RELEASE-NOTES-mac.txt. The macOS counterpart of build/release.py.
# WRITTEN ON WINDOWS, NOT YET RUN ON A MAC: read docs/BUILDING-MAC.md first.
#
# Run (from anywhere):  FFMPEG=<static arm64 ffmpeg> FFMPEG_SOURCE=<its source archive> \
#                       FFMPEG_LIBS_SOURCE=<the sources of the libraries built into it> build/mac/release_mac.sh
#                       add --skip-tests only to rebuild after a test run
# Needs: .venv with requirements.txt, requirements-captions.txt, requirements-dev.txt and requirements-build.txt; the model
# (tools/fetch_models.py); FFMPEG, FFMPEG_SOURCE and FFMPEG_LIBS_SOURCE (the GPL needs the COMPLETE source to go out
# with the program: FFmpeg's and that of every library built into it; the build settings are written next to them).
# Nothing is signed or notarized, and nothing is uploaded.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
OUT="$ROOT/dist/release-mac"
SKIP_TESTS=0
[[ "${1:-}" == "--skip-tests" ]] && SKIP_TESTS=1

step() { printf '\n== %s\n' "$1"; }
fail() { echo "$1" >&2; exit 1; }

# Temporary folders are removed however the script ends (normal end, error, Ctrl C)
STATE=""
cleanup() {
    if [[ -n "$STATE" ]]; then rm -rf "$STATE"; fi
    return 0
}
trap cleanup EXIT

# ---------- checked first, before anything slow ----------
[[ "$(uname)" == "Darwin" ]] || fail "release_mac.sh runs on macOS only (Windows: build/release.py)."
[[ "$(uname -m)" == "arm64" ]] || fail "Build on a Mac with Apple silicon (arm64)."
[[ -x "$PY" ]] || fail "No .venv: python3 -m venv .venv, then install the requirements (docs/BUILDING-MAC.md)."
[[ -n "${FFMPEG:-}" && -x "$FFMPEG" ]] || fail "Set FFMPEG=<path to the static arm64 ffmpeg> (docs/BUILDING-MAC.md: FFmpeg)."
[[ -n "${FFMPEG_SOURCE:-}" && -f "$FFMPEG_SOURCE" ]] ||
    fail "Set FFMPEG_SOURCE=<the source archive of that exact ffmpeg build>. It ships with the release (GPL)."
[[ -n "${FFMPEG_LIBS_SOURCE:-}" && -f "$FFMPEG_LIBS_SOURCE" ]] ||
    fail "Set FFMPEG_LIBS_SOURCE=<one archive with the sources of the libraries built into that ffmpeg>. It ships with the release (GPL)."
FILE_INFO="$(file "$FFMPEG")"
[[ "$FILE_INFO" == *arm64* ]] || fail "$FFMPEG is not an arm64 program."
# A static build: nothing from Homebrew or another folder on this Mac (only the system's own libraries).
# Output is captured first: a pipe into grep -q can end early and fail under pipefail.
LIBS_OUTSIDE="$(otool -L "$FFMPEG" | tail -n +2 | grep -v -E "^[[:space:]]*(/usr/lib/|/System/Library/)" || true)"
if [[ -n "$LIBS_OUTSIDE" ]]; then
    echo "$LIBS_OUTSIDE" >&2
    fail "$FFMPEG links to libraries outside macOS itself: use a static build (docs/BUILDING-MAC.md: FFmpeg)."
fi
VER="$("$PY" -c "import version; print(version.VERSION)")"

step "App icon: dist/mac-icon/RedactStudio.icns, made from the largest PNG in assets/ (not assets/samples)"
ICON_DIR="$ROOT/dist/mac-icon"
if [[ -f "$ROOT/assets/RedactStudio.icns" ]]; then
    echo "Using assets/RedactStudio.icns"
else
    SRC="$(find "$ROOT/assets" -name '*.png' -not -path "$ROOT/assets/samples/*" -exec stat -f '%z %N' {} + |
        sort -rn | sed -n 1p | cut -d' ' -f2-)"
    [[ -n "$SRC" && -f "$SRC" ]] || fail "No PNG in assets/ to make the app icon from."
    echo "From: $SRC"
    ICONSET="$ICON_DIR/RedactStudio.iconset"
    rm -rf "$ICONSET"
    mkdir -p "$ICONSET"
    for SIZE in 16 32 128 256 512; do
        sips -z "$SIZE" "$SIZE" "$SRC" --out "$ICONSET/icon_${SIZE}x${SIZE}.png" >/dev/null
        DOUBLE=$((SIZE * 2))
        sips -z "$DOUBLE" "$DOUBLE" "$SRC" --out "$ICONSET/icon_${SIZE}x${SIZE}@2x.png" >/dev/null
    done
    iconutil -c icns "$ICONSET" -o "$ICON_DIR/RedactStudio.icns"
    rm -rf "$ICONSET"
fi

step "The captions model: every file there, with its pinned checksum (tools/fetch_models.py --check)"
"$PY" tools/fetch_models.py --check || fail "Run:  .venv/bin/python tools/fetch_models.py"

step "Licence notices with the Mac's own wording (tools/notices.py), naming the bundled ffmpeg build"
FFMPEG_INFO="$("$FFMPEG" -hide_banner -version)"  # (whole output first: no pipe to head, which fails under pipefail)
REDACTSTUDIO_FFMPEG_BUILD="${FFMPEG_INFO%%$'\n'*}"
export REDACTSTUDIO_FFMPEG_BUILD
"$PY" tools/notices.py

if [[ $SKIP_TESTS == 0 ]]; then
    step "Every check: format, lint, all tests, zero network (tools/check.py)"
    "$PY" -u tools/check.py
fi

step "Licence notices"
"$PY" tools/notices.py

rm -rf "$OUT"
mkdir -p "$OUT"
for CAPTIONS in 1 0; do
    if [[ $CAPTIONS == 1 ]]; then NAME="with captions"; SUFFIX=""; else NAME="without captions"; SUFFIX="-NoCaptions"; fi
    step "Build (PyInstaller), $NAME"
    DIST="$ROOT/dist/mac$SUFFIX"
    REDACTSTUDIO_NO_CAPTIONS=$((1 - CAPTIONS)) FFMPEG="$FFMPEG" "$PY" -m PyInstaller --noconfirm \
        --distpath "$DIST" --workpath "$ROOT/build/mac/work$SUFFIX" build/mac/RedactStudio-mac.spec
    APP="$DIST/RedactStudio.app"
    # The app must start: the packaged self-test opens nothing and quits (developer switch, never in a user's run)
    step "Start the built app once ($NAME)"
    STATE="$(mktemp -d)"  # (removed by cleanup, also when the app fails to start)
    REDACTSTUDIO_DEV=1 REDACTSTUDIO_DATA="$STATE/data" REDACTSTUDIO_SHOT="$STATE/shot.png" \
        REDACTSTUDIO_STATE="$STATE/state.json" "$APP/Contents/MacOS/RedactStudio"
    [[ -f "$STATE/state.json" ]] || fail "The built app did not start ($NAME)."
    cat "$STATE/state.json"; echo
    rm -rf "$STATE"
    STATE=""
    step "Disk image, $NAME"
    build/mac/make_dmg.sh "$APP" "$OUT/RedactStudio-$VER-mac-arm64$SUFFIX.dmg"
done
cp "$FFMPEG_SOURCE" "$FFMPEG_LIBS_SOURCE" "$OUT/"
"$FFMPEG" -hide_banner -buildconf > "$OUT/ffmpeg-build-settings.txt"

step "Software bill of materials (CycloneDX, tools/sbom.py --target mac; FFmpeg named from REDACTSTUDIO_FFMPEG_BUILD)"
"$PY" tools/sbom.py --target mac "$OUT/RedactStudio-$VER-mac-arm64-sbom.cdx.json"

step "Release notes and checksums"
cat > "$OUT/RELEASE-NOTES-mac.txt" <<EOF
RedactStudio $VER for macOS (Apple silicon, macOS 14 or later)

RedactStudio-$VER-mac-arm64.dmg              with captions and speech tools (the speech model is inside)
RedactStudio-$VER-mac-arm64-NoCaptions.dmg   without captions (much smaller)
$(basename "$FFMPEG_SOURCE")   the source code of the bundled ffmpeg (GPL)
$(basename "$FFMPEG_LIBS_SOURCE")   the source code of the libraries built into it
ffmpeg-build-settings.txt   how it was built
RedactStudio-$VER-mac-arm64-sbom.cdx.json   the software bill of materials (CycloneDX)

Open the .dmg and drag RedactStudio to Applications. This build is not signed with a developer ID or
notarized: the first time, macOS stops it. On macOS 14, Control-click RedactStudio in Applications and choose Open;
on macOS 15 or later, use System Settings > Privacy & Security > Open Anyway (docs/BUILDING-MAC.md).
$("$PY" -c "import version; print(version.ffmpeg_source_note())")
EOF
(cd "$OUT" && shasum -a 256 -- * | grep -v SHA256SUMS > SHA256SUMS.txt)
cat "$OUT/SHA256SUMS.txt"
echo
echo "Done: $OUT"
