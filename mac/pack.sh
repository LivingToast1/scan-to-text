#!/bin/bash
# Makes ScanToText-<version>-mac.zip in the folder given (default: dist)
set -e
cd "$(dirname "$0")/.."
OUT=${1:-dist}
mkdir -p "$OUT"
OUT=$(cd "$OUT"; pwd)
VERSION=$(sed -n "s/^__version__ = '\(.*\)'/\1/p" scantotext/__init__.py)
NAME=ScanToText-$VERSION-mac
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

mkdir "$WORK/$NAME"
cp -R mac scantotext packaging licenses LICENSE README.md pyproject.toml "$WORK/$NAME/"
cd "$WORK/$NAME"
find . -name __pycache__ -prune -exec rm -rf {} +
rm mac/pack.sh
mv "mac/Install Scan to Text.command" mac/INSTALL-MAC.txt .
for FILE in INSTALL-MAC.txt mac/Info.plist; do
  sed "s/@VERSION@/$VERSION/g" "$FILE" > "$WORK/filled"
  cat "$WORK/filled" > "$FILE"
done

cd "$WORK"
rm -f "$OUT/$NAME.zip"
if command -v zip >/dev/null; then
  zip -qry "$OUT/$NAME.zip" "$NAME"
else
  python3 -m zipfile -c "$OUT/$NAME.zip" "$NAME"
fi
echo "Built $OUT/$NAME.zip"
