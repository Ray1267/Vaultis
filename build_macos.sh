#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -d ".venv" ]; then
  echo "Missing .venv. Create it first." >&2
  exit 1
fi

# shellcheck disable=SC1091
source ".venv/bin/activate"

if ! python -m pip show pyinstaller >/dev/null 2>&1; then
  python -m pip install pyinstaller
fi

export PYINSTALLER_CACHE_DIR="/tmp/pyinstaller-cache"

rm -rf dist build
ICON_SRC="assets/icon.png"
ICON_OUT="build/Vaultis.icns"
ICONSET_DIR="build/icon.iconset"

if [ ! -f "$ICON_SRC" ]; then
  echo "Missing icon: assets/icon.png" >&2
  exit 1
fi

if ! command -v sips >/dev/null 2>&1; then
  echo "Missing required tool: sips" >&2
  exit 1
fi

if ! command -v iconutil >/dev/null 2>&1; then
  echo "Missing required tool: iconutil" >&2
  exit 1
fi

WIDTH="$(sips -g pixelWidth "$ICON_SRC" 2>/dev/null | awk '/pixelWidth/ {print $2}')"
HEIGHT="$(sips -g pixelHeight "$ICON_SRC" 2>/dev/null | awk '/pixelHeight/ {print $2}')"
if [ -z "${WIDTH}" ] || [ -z "${HEIGHT}" ] || [ "${WIDTH}" != "${HEIGHT}" ]; then
  echo "Icon must be square (e.g. 1024x1024)." >&2
  exit 1
fi

mkdir -p "$ICONSET_DIR"
sips -z 16 16 "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16.png" >/dev/null
sips -z 32 32 "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16@2x.png" >/dev/null
sips -z 32 32 "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32.png" >/dev/null
sips -z 64 64 "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32@2x.png" >/dev/null
sips -z 128 128 "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128.png" >/dev/null
sips -z 256 256 "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128@2x.png" >/dev/null
sips -z 256 256 "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256.png" >/dev/null
sips -z 512 512 "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256@2x.png" >/dev/null
sips -z 512 512 "$ICON_SRC" --out "$ICONSET_DIR/icon_512x512.png" >/dev/null
sips -z 1024 1024 "$ICON_SRC" --out "$ICONSET_DIR/icon_512x512@2x.png" >/dev/null

iconutil -c icns "$ICONSET_DIR" -o "$ICON_OUT"

python -m PyInstaller --clean --noconfirm vaultis.spec

if [ ! -f "dist/Vaultis.app/Contents/Resources/Vaultis.icns" ]; then
  echo "Icon was not applied to the app bundle." >&2
  exit 1
fi

HELP_OUT="$(dist/Vaultis.app/Contents/MacOS/Vaultis --help)"
echo "$HELP_OUT" | grep -q -- "--cli"

printf "exit\n" | dist/Vaultis.app/Contents/MacOS/Vaultis --cli >/tmp/vaultis_cli_check.txt 2>&1 || true
grep -q "Vaultis, local-first AI assistant" /tmp/vaultis_cli_check.txt

echo "Icon applied: build/Vaultis.icns"
echo "Build complete: dist/Vaultis.app"
