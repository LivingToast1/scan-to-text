#!/bin/bash
# Builds the Flatpak and writes dist/ScanToText-1.2.0-x86_64.flatpak
# Needs: flatpak install --user flathub org.flatpak.Builder org.gnome.Platform//51 org.gnome.Sdk//51
set -e
cd "$(dirname "$0")"; A=local.scantotext.ScanToText; W=${BUILD_DIR:-$PWD/build}; mkdir -p "$W" ../dist
if command -v flatpak-builder >/dev/null; then FB=(flatpak-builder); else FB=(flatpak run --filesystem="$(realpath ..)" --filesystem="$W" org.flatpak.Builder); fi
"${FB[@]}" --user --force-clean --disable-rofiles-fuse --state-dir="$W/state" --repo="$W/repo" "$W/app" "$A.json"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo "$W/repo" "../dist/ScanToText-1.2.0-x86_64.flatpak" "$A"
echo "Built dist/ScanToText-1.2.0-x86_64.flatpak"
