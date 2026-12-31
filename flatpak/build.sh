#!/bin/bash
# Builds the Flatpak and writes dist/ScanToText-<version>-x86_64.flatpak
# Needs: flatpak install --user flathub org.flatpak.Builder org.gnome.Platform//51 org.gnome.Sdk//51
set -e
cd "$(dirname "$0")"
app=local.scantotext.ScanToText
version=$(sed -n "s/^__version__ = '\(.*\)'/\1/p" ../scantotext/__init__.py)
work=${BUILD_DIR:-$PWD/build}
out=../dist/ScanToText-$version-x86_64.flatpak
mkdir -p "$work" ../dist

if command -v flatpak-builder >/dev/null; then
  builder=(flatpak-builder)
else
  builder=(flatpak run --filesystem="$(realpath ..)" --filesystem="$work" org.flatpak.Builder)
fi
"${builder[@]}" --user --force-clean --disable-rofiles-fuse --state-dir="$work/state" --repo="$work/repo" "$work/app" "$app.json"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo "$work/repo" "$out" "$app"
echo "Built ${out#../}"
