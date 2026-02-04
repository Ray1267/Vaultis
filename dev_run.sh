#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Edit source files only: ${ROOT_DIR}/app/vaultis.py and ${ROOT_DIR}/app/indexer.py"

if [ "${1-}" = "--cli" ]; then
  python "${ROOT_DIR}/app/vaultis.py" --cli
else
  python "${ROOT_DIR}/app/vaultis.py"
fi
