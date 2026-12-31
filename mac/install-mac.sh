#!/bin/bash
# Installs Scan to Text on a Mac (macOS 12 or later, Apple or Intel processor), for the current user only.
#   bash install-mac.sh              install or update
#   bash install-mac.sh --uninstall  remove
set -e

if [ "$(uname -s)" != Darwin ] && [ -z "$STT_PLATFORM" ]; then
  echo "This installer is for macOS. On Linux use install.sh." >&2
  exit 1
fi

SOURCE=$(cd "$(dirname "$0")/.."; pwd)
HOME_DIR="$HOME/Library/scan-to-text"
APP="$HOME/Applications/Scan to Text.app"
COMMAND="$HOME/.local/bin/scan-to-text"
PY="$HOME_DIR/env/bin/python"
LOG="$HOME_DIR/install.log"
LLAMA_URL=https://github.com/ggml-org/llama.cpp/releases/download/b13813/llama-b13813-bin-macos-arm64.tar.gz
LLAMA_SUM=4f8ed3be5577d5786174625b6bb956fed4ed70d5ff8ec0857afaf4b2f3621bcb

if [ "$1" = --uninstall ]; then
  rm -rf "$HOME_DIR" "$APP" "$COMMAND"
  echo "Removed. Model files that you downloaded yourself were not touched."
  exit
fi

# Under Rosetta, uname reports an Intel processor on an Apple one
ARCH=$(uname -m)
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]; then ARCH=arm64; fi
case $ARCH in
  arm64) PLATFORM=osx-arm64 ;;
  *) PLATFORM=osx-64 ;;
esac
PLATFORM=${STT_PLATFORM:-$PLATFORM}

# run a command quietly; if it fails, show the end of its output
quiet() {
  "$@" >"$LOG" 2>&1 || { tail -5 "$LOG" >&2; exit 1; }
}

# check FILE SHA256
check() {
  if ! echo "$2  $1" | shasum -a 256 -c - >/dev/null; then
    rm -f "$1"
    echo "A download was damaged: $1. Run the installer again." >&2
    exit 1
  fi
}

# starter PROGRAM FILE: writes a small script that starts the program with its own Tesseract and libraries
starter() {
  {
    echo '#!/bin/bash'
    printf 'export SCANTOTEXT_TESSERACT=%q\n' "$HOME_DIR/env/bin/tesseract"
    printf 'export TESSDATA_PREFIX=%q\n' "$HOME_DIR/tessdata"
    printf 'export SCANTOTEXT_LLAMA=%q\n' "$LLAMA"
    printf 'export XDG_DATA_DIRS=%q\n' "$HOME_DIR/env/share"
    printf 'export GSETTINGS_SCHEMA_DIR=%q\n' "$HOME_DIR/env/share/glib-2.0/schemas"
    echo 'export GSK_RENDERER=${GSK_RENDERER:-cairo}  # the window stayed black with OpenGL on a Mac without a graphics card'
    printf 'exec %q "$@"\n' "$HOME_DIR/env/bin/$1"
  } > "$2"
  chmod +x "$2"
}

mkdir -p "$HOME_DIR/tessdata" "$HOME/Applications" "$HOME/.local/bin"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "1 of 4: parts of the program (about 300 MB)"
if [ ! -f "$HOME_DIR/env/.done" ]; then
  MAMBA="$HOME_DIR/mm"
  rm -rf "$HOME_DIR/env"
  mkdir -p "$MAMBA"
  curl -fL --progress-bar -o "$MAMBA/micromamba" \
    "https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-$PLATFORM"
  chmod +x "$MAMBA/micromamba"
  export MAMBA_ROOT_PREFIX="$MAMBA" CONDA_PKGS_DIRS="$MAMBA/pkgs"
  quiet "$MAMBA/micromamba" --no-rc create -y --platform "$PLATFORM" -p "$HOME_DIR/env" \
    --override-channels -c conda-forge \
    python=3.13 harfbuzz pygobject gtk4 libadwaita adwaita-icon-theme librsvg glib-tools "tesseract>=5.3" pillow numpy pip setuptools
  quiet "$HOME_DIR/env/bin/glib-compile-schemas" "$HOME_DIR/env/share/glib-2.0/schemas"
  rm -rf "$MAMBA"
  touch "$HOME_DIR/env/.done"
fi

echo "2 of 4: language data (about 64 MB)"
while read -r SUM FILE; do
  TARGET="$HOME_DIR/tessdata/$FILE"
  if [ ! -s "$TARGET" ]; then
    curl -fsSL -o "$WORK/part" "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$FILE"
    mv "$WORK/part" "$TARGET"
  fi
  check "$TARGET" "$SUM"
done < "$SOURCE/packaging/tessdata.sha256"

echo "3 of 4: the program"
mkdir "$WORK/source"
cp -R "$SOURCE/scantotext" "$SOURCE/pyproject.toml" "$SOURCE/README.md" "$SOURCE/LICENSE" "$WORK/source/"
quiet "$PY" -m pip install -q --disable-pip-version-check --no-warn-script-location \
  --upgrade --force-reinstall --no-deps "$WORK/source"
quiet "$PY" -m pip install -q --disable-pip-version-check "pypdfium2>=4.30" "fpdf2==2.9.0"

# llama-server runs the optional local model. This installer has it only for Apple processors.
LLAMA=
if [ "$PLATFORM" = osx-arm64 ]; then
  LLAMA="$HOME_DIR/llama/llama-server"
  if [ ! -x "$LLAMA" ]; then
    curl -fsSL -o "$WORK/llama.tgz" "$LLAMA_URL"
    check "$WORK/llama.tgz" "$LLAMA_SUM"
    mkdir -p "$HOME_DIR/llama"
    tar xzf "$WORK/llama.tgz" -C "$HOME_DIR/llama" --strip-components=1
  fi
else
  LLAMA=$(command -v llama-server || true)
fi

echo "4 of 4: the application"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$SOURCE/mac/Info.plist" "$APP/Contents/"
cp "$SOURCE/mac/icon.icns" "$APP/Contents/Resources/"
starter scan-to-text-gui "$APP/Contents/MacOS/scan-to-text-gui"
starter scan-to-text "$COMMAND"

# both parts must start before the installation counts as finished
"$COMMAND" tools >/dev/null
"$PY" -c '
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
'
echo "Done. Open \"Scan to Text\" in the Applications folder of your home folder. Command line: $COMMAND"
