#!/bin/bash
# Makes ScanToText-1.2.0-mac.zip in the folder given (default: dist)
set -e
cd "$(dirname "$0")/.."; mkdir -p "${1:-dist}"; O=$(cd "${1:-dist}"; pwd); V=ScanToText-1.2.0-mac; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; mkdir "$W/$V"
cp -R mac scantotext packaging licenses LICENSE README.md pyproject.toml "$W/$V/"; find "$W" -name __pycache__ -prune -exec rm -rf {} +; rm "$W/$V/mac/pack.sh"
mv "$W/$V/mac/Install Scan to Text.command" "$W/$V/mac/INSTALL-MAC.txt" "$W/$V/"; rm -f "$O/$V.zip"; cd "$W"
if command -v zip >/dev/null; then zip -qry "$O/$V.zip" "$V"; else python3 -m zipfile -c "$O/$V.zip" "$V"; fi
echo "Built $O/$V.zip"
