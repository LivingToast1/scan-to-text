#!/bin/bash
# Builds and installs Scan to Text from this folder, for the current user only.
set -e

usage() {
  cat <<'U'
Use: ./install.sh [options]
  --prefix DIR       where to install (default ~/.local)
  --cli-only         command line only; no window, no GTK needed
  --fetch-tesseract  download Tesseract from conda-forge instead of using the installed one
  --tesseract FILE   use this tesseract program
  --tessdata DIR     use this language data instead of downloading it
  --fetch-model      also download the local model GLM-OCR (about 1.4 GB) and the program that runs it
  --llama FILE       use this llama-server program for the local model
  --uninstall        remove the program from the prefix
U
}

fail() {
  echo "$1" >&2
  exit 1
}

# get ADDRESS SHA256 FILE: downloads a file once and checks it
get() {
  if [ ! -s "$3" ]; then
    curl -fL --progress-bar -o "$3.part" "$1"
    mv "$3.part" "$3"
  fi
  echo "$2  $3" | sha256sum -c --quiet || { rm -f "$3"; exit 1; }
}

source_dir=$(cd "$(dirname "$0")"; pwd)
app=local.scantotext.ScanToText
prefix=$HOME/.local
cli_only= fetch_tesseract= fetch_model= uninstall= tesseract= tessdata= llama=

while [ $# -gt 0 ]; do
  case $1 in
    --prefix) prefix=$(realpath -m "$2"); shift ;;
    --cli-only) cli_only=1 ;;
    --fetch-tesseract) fetch_tesseract=1 ;;
    --tesseract) tesseract=$(realpath -s "$2"); shift ;;
    --tessdata) tessdata=$(realpath "$2"); shift ;;
    --fetch-model) fetch_model=1 ;;
    --llama) llama=$(realpath -s "$2"); shift ;;
    --uninstall) uninstall=1 ;;
    -h | --help) usage; exit ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

home=$prefix/share/scan-to-text
bin=$prefix/bin
desktop=$prefix/share/applications/$app.desktop
metainfo=$prefix/share/metainfo/$app.metainfo.xml
icon=$prefix/share/icons/hicolor/scalable/apps/$app.svg

if [ -n "$uninstall" ]; then
  rm -rf "$home" "$bin/scan-to-text" "$bin/scan-to-text-gui" "$desktop" "$metainfo" "$icon"
  echo Removed.
  exit
fi

# --- what must be there already
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 or later is needed."
if [ -z "$cli_only" ]; then
  python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' 2>/dev/null ||
    fail "The window needs GTK 4 and libadwaita for Python. On Debian or Ubuntu:
  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
On Fedora: sudo dnf install python3-gobject gtk4 libadwaita
Or use --cli-only."
fi
mkdir -p "$home" "$bin"

# --- Tesseract
if [ -n "$fetch_tesseract" ]; then
  tesseract=$home/engine/bin/tesseract
  if [ ! -x "$tesseract" ]; then
    case $(uname -m) in
      x86_64) machine=linux-64 ;;
      aarch64) machine=linux-aarch64 ;;
      *) fail "No download for this processor." ;;
    esac
    mm=$home/mm
    mkdir -p "$mm"
    curl -fsSL "https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-$machine" -o "$mm/micromamba"
    chmod +x "$mm/micromamba"
    HOME=$mm XDG_CACHE_HOME=$mm MAMBA_ROOT_PREFIX=$mm "$mm/micromamba" create -y -p "$home/engine" \
      --override-channels -c conda-forge "tesseract>=5.3" >"$home/engine.log" 2>&1 ||
      { tail -5 "$home/engine.log" >&2; exit 1; }
    rm -rf "$mm" "$home/engine.log"
  fi
fi
[ -n "$tesseract" ] || tesseract=$(command -v tesseract || true)
if [ -z "$tesseract" ] || ! "$tesseract" --version 2>&1 | head -1 | grep -Eq ' v?5\.'; then
  fail "Tesseract 5 is needed: sudo apt install tesseract-ocr (or dnf install tesseract), or use --fetch-tesseract."
fi

# --- language data
if [ -z "$tessdata" ]; then
  tessdata=$home/tessdata
  mkdir -p "$tessdata"
  cd "$tessdata"
  while read -r _ file; do
    [ -s "$file" ] && continue
    curl -fsSL -o "$file.part" "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$file"
    mv "$file.part" "$file"
  done <"$source_dir/packaging/tessdata.sha256"
  sha256sum -c --quiet "$source_dir/packaging/tessdata.sha256"
  cd "$source_dir"
fi

# --- the local model and the program that runs it
if [ -n "$fetch_model" ]; then
  if [ -z "$llama" ]; then
    [ "$(uname -m)" = x86_64 ] || fail "Give your own llama-server with --llama FILE on this processor."
    get https://github.com/ggml-org/llama.cpp/releases/download/b13813/llama-b13813-bin-ubuntu-vulkan-x64.tar.gz \
      7b00c343711b67a3b3fd35db629041b88fe41be7ec6b61febf5af7f5ed3ff4e9 "$home/llama.tgz"
    rm -rf "$home/llama"
    mkdir "$home/llama"
    tar xzf "$home/llama.tgz" -C "$home/llama" --strip-components=1
    rm "$home/llama.tgz"
  fi
  mkdir -p "$home/model"
  model=https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main
  get $model/GLM-OCR-Q8_0.gguf \
    45bc244a6446aff850521dc41f18bc8d7105ad5f0c2c8c28af04e7cc4f4d50b1 "$home/model/GLM-OCR-Q8_0.gguf"
  get $model/mmproj-GLM-OCR-Q8_0.gguf \
    9c4b58e33e316ed142eb5dcb41abec3844d3e6e5dc361ffb782c3fa9d175141f "$home/model/mmproj-GLM-OCR-Q8_0.gguf"
fi
if [ -z "$llama" ]; then
  if [ -x "$home/llama/llama-server" ]; then
    llama=$home/llama/llama-server
  else
    llama=$(command -v llama-server || true)
  fi
fi

# --- the program itself
site=--system-site-packages
names="scan-to-text scan-to-text-gui"
if [ -n "$cli_only" ]; then
  site=
  names=scan-to-text
fi
rm -rf "$home/venv"
python3 -m venv $site "$home/venv" || fail "Python venv is missing: sudo apt install python3-venv"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r "$source_dir/scantotext" "$source_dir/pyproject.toml" "$source_dir/README.md" "$source_dir/LICENSE" "$work/"
"$home/venv/bin/python" -m pip install -q --disable-pip-version-check "$work"
for name in $names; do
  rm -f "$bin/$name"
  printf '#!/bin/bash\nexport SCANTOTEXT_TESSERACT=%q TESSDATA_PREFIX=%q SCANTOTEXT_LLAMA=%q\nexec %q "$@"\n' \
    "$tesseract" "$tessdata" "$llama" "$home/venv/bin/$name" >"$bin/$name"
  chmod +x "$bin/$name"
done
if [ -z "$cli_only" ]; then
  install -Dm644 "$source_dir/packaging/$app.svg" "$icon"
  install -Dm644 "$source_dir/packaging/$app.metainfo.xml" "$metainfo"
  mkdir -p "$(dirname "$desktop")"
  sed "s#^Exec=scan-to-text-gui#Exec=\"$bin/scan-to-text-gui\"#" "$source_dir/packaging/$app.desktop" >"$desktop"
fi

"$bin/scan-to-text" --version >/dev/null
echo "Installed: $bin/scan-to-text${cli_only:+ (command line only)}"
[ -z "$fetch_model" ] || echo "Local model folder: $home/model"
case :$PATH: in
  *:"$bin":*) ;;
  *) echo "Add $bin to PATH to run it by name." ;;
esac
