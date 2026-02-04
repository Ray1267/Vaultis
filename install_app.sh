#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

"${ROOT_DIR}/build_macos.sh"

rm -rf /Applications/Vaultis.app
cp -R "${ROOT_DIR}/dist/Vaultis.app" /Applications/Vaultis.app
xattr -dr com.apple.quarantine /Applications/Vaultis.app

echo "UI: open /Applications/Vaultis.app"
echo "CLI: /Applications/Vaultis.app/Contents/MacOS/Vaultis --cli"
