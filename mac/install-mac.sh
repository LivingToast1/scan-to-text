#!/bin/bash
# Installs Scan to Text on a Mac (macOS 12 or later, Apple or Intel processor), for the current user only.
#   bash install-mac.sh              install or update
#   bash install-mac.sh --uninstall  remove
set -e
[ "$(uname -s)" = Darwin ] || [ -n "$STT_PLATFORM" ] || { echo "This installer is for macOS. On Linux use install.sh." >&2; exit 1; }
S=$(cd "$(dirname "$0")/.."; pwd); H="$HOME/Library/scan-to-text"; A="$HOME/Applications/Scan to Text.app"; C="$HOME/.local/bin/scan-to-text"
if [ "$1" = --uninstall ]; then rm -rf "$H" "$A" "$C"; echo "Removed. Model files that you downloaded yourself were not touched."; exit; fi
ARCH=$(uname -m); [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] && ARCH=arm64
case $ARCH in arm64) M=osx-arm64;; *) M=osx-64;; esac; M=${STT_PLATFORM:-$M}
check(){ echo "$2  $1" | shasum -a 256 -c - >/dev/null || { rm -f "$1"; echo "A download was damaged: $1. Run the installer again." >&2; exit 1; }; }
mkdir -p "$H/tessdata" "$HOME/Applications" "$HOME/.local/bin"
echo "1 of 4: parts of the program (about 300 MB)"
if [ ! -f "$H/env/.done" ]; then
  rm -rf "$H/env"; mkdir -p "$H/mm"; curl -fL --progress-bar "https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-$M" -o "$H/mm/micromamba"; chmod +x "$H/mm/micromamba"
  MAMBA_ROOT_PREFIX="$H/mm" CONDA_PKGS_DIRS="$H/mm/pkgs" "$H/mm/micromamba" --no-rc create -y --platform "$M" -p "$H/env" --override-channels -c conda-forge python=3.13 pygobject gtk4 libadwaita adwaita-icon-theme librsvg "tesseract>=5.3" pillow numpy pip setuptools >"$H/install.log" 2>&1 || { tail -5 "$H/install.log" >&2; exit 1; }
  rm -rf "$H/mm"; touch "$H/env/.done"
fi
echo "2 of 4: language data (about 40 MB)"
while read -r sum f; do [ -s "$H/tessdata/$f" ] || { curl -fsSL -o "$H/tessdata/part" "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$f"; mv "$H/tessdata/part" "$H/tessdata/$f"; }; check "$H/tessdata/$f" "$sum"; done < "$S/packaging/tessdata.sha256"
echo "3 of 4: the program"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cp -R "$S/scantotext" "$S/pyproject.toml" "$S/README.md" "$S/LICENSE" "$W/"
"$H/env/bin/python" -m pip install -q --disable-pip-version-check --no-warn-script-location --upgrade --force-reinstall --no-deps "$W" >"$H/install.log" 2>&1 || { tail -5 "$H/install.log" >&2; exit 1; }; "$H/env/bin/python" -m pip install -q --disable-pip-version-check "pypdfium2>=4.30" "fpdf2>=2.7.9"
L=
if [ "$M" = osx-arm64 ]; then          # the program that runs an optional local model; none is offered here for Intel Macs
  if [ ! -x "$H/llama/llama-server" ]; then curl -fsSL -o "$W/llama.tgz" https://github.com/ggml-org/llama.cpp/releases/download/b13813/llama-b13813-bin-macos-arm64.tar.gz; check "$W/llama.tgz" 4f8ed3be5577d5786174625b6bb956fed4ed70d5ff8ec0857afaf4b2f3621bcb; mkdir -p "$H/llama"; tar xzf "$W/llama.tgz" -C "$H/llama" --strip-components=1; fi
  L="$H/llama/llama-server"
fi
[ -n "$L" ] || L=$(command -v llama-server || true)
start(){ printf '#!/bin/bash\nexport SCANTOTEXT_TESSERACT=%q TESSDATA_PREFIX=%q SCANTOTEXT_LLAMA=%q XDG_DATA_DIRS=%q GSETTINGS_SCHEMA_DIR=%q\nexec %q "$@"\n' "$H/env/bin/tesseract" "$H/tessdata" "$L" "$H/env/share" "$H/env/share/glib-2.0/schemas" "$H/env/bin/$1" > "$2"; chmod +x "$2"; }
echo "4 of 4: the application"
rm -rf "$A"; mkdir -p "$A/Contents/MacOS" "$A/Contents/Resources"; cp "$S/mac/Info.plist" "$A/Contents/"; cp "$S/mac/icon.icns" "$A/Contents/Resources/"
start scan-to-text-gui "$A/Contents/MacOS/scan-to-text-gui"; start scan-to-text "$C"
SCANTOTEXT_TESSERACT="$H/env/bin/tesseract" TESSDATA_PREFIX="$H/tessdata" "$H/env/bin/scan-to-text" tools >/dev/null
"$H/env/bin/python" -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1"); from gi.repository import Gtk,Adw'
echo "Done. Open \"Scan to Text\" in the Applications folder of your home folder. Command line: $C"
