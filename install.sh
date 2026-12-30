#!/bin/bash
# Builds and installs Scan to Text from this folder, for the current user only.
set -e
usage(){ cat <<'U'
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
S=$(cd "$(dirname "$0")"; pwd); P=$HOME/.local; CLI=; FETCH=; T=; D=; U=; MOD=; L=; A=local.scantotext.ScanToText
while [ $# -gt 0 ]; do case $1 in
  --prefix) P=$(realpath -m "$2"); shift;; --cli-only) CLI=1;; --fetch-tesseract) FETCH=1;; --tesseract) T=$(realpath -s "$2"); shift;; --tessdata) D=$(realpath "$2"); shift;; --fetch-model) MOD=1;; --llama) L=$(realpath -s "$2"); shift;; --uninstall) U=1;; -h|--help) usage; exit;; *) usage >&2; exit 2;; esac; shift; done
H=$P/share/scan-to-text
if [ -n "$U" ]; then rm -rf "$H" "$P/bin/scan-to-text" "$P/bin/scan-to-text-gui" "$P/share/applications/$A.desktop" "$P/share/metainfo/$A.metainfo.xml" "$P/share/icons/hicolor/scalable/apps/$A.svg"; echo Removed.; exit; fi
python3 -c 'import sys; sys.exit(sys.version_info<(3,10))' || { echo "Python 3.10 or later is needed." >&2; exit 1; }
if [ -z "$CLI" ]; then python3 -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1")' 2>/dev/null || { echo "The window needs GTK 4 and libadwaita for Python. On Debian or Ubuntu:
  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
On Fedora: sudo dnf install python3-gobject gtk4 libadwaita
Or use --cli-only." >&2; exit 1; }; fi
mkdir -p "$H" "$P/bin"
if [ -n "$FETCH" ]; then
  if [ ! -x "$H/engine/bin/tesseract" ]; then
    case $(uname -m) in x86_64) M=linux-64;; aarch64) M=linux-aarch64;; *) echo "No download for this processor." >&2; exit 1;; esac
    mkdir -p "$H/mm"; curl -fsSL "https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-$M" -o "$H/mm/micromamba"; chmod +x "$H/mm/micromamba"
    HOME=$H/mm XDG_CACHE_HOME=$H/mm MAMBA_ROOT_PREFIX=$H/mm "$H/mm/micromamba" create -y -p "$H/engine" --override-channels -c conda-forge "tesseract>=5.3" >"$H/engine.log" 2>&1 || { tail -5 "$H/engine.log" >&2; exit 1; }; rm -rf "$H/mm" "$H/engine.log"
  fi
  T=$H/engine/bin/tesseract
fi
[ -n "$T" ] || T=$(command -v tesseract || true)
[ -n "$T" ] && "$T" --version 2>&1 | head -1 | grep -Eq ' v?5\.' || { echo "Tesseract 5 is needed: sudo apt install tesseract-ocr (or dnf install tesseract), or use --fetch-tesseract." >&2; exit 1; }
if [ -z "$D" ]; then
  D=$H/tessdata; mkdir -p "$D"
  (cd "$D"; for l in eng enm lat grc ell deu frk fra frm ita spa heb osd; do [ -s $l.traineddata ] || { curl -fsSL -o $l.part https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$l.traineddata; mv $l.part $l.traineddata; }; done; sha256sum -c --quiet "$S/packaging/tessdata.sha256")
fi
get(){ [ -s "$3" ] || { curl -fL --progress-bar -o "$3.part" "$1"; mv "$3.part" "$3"; }; echo "$2  $3" | sha256sum -c --quiet || { rm -f "$3"; exit 1; }; }
if [ -n "$MOD" ]; then
  if [ -z "$L" ]; then [ "$(uname -m)" = x86_64 ] || { echo "Give your own llama-server with --llama FILE on this processor." >&2; exit 1; }
    get https://github.com/ggml-org/llama.cpp/releases/download/b13813/llama-b13813-bin-ubuntu-vulkan-x64.tar.gz 7b00c343711b67a3b3fd35db629041b88fe41be7ec6b61febf5af7f5ed3ff4e9 "$H/llama.tgz"
    rm -rf "$H/llama"; mkdir "$H/llama"; tar xzf "$H/llama.tgz" -C "$H/llama" --strip-components=1; rm "$H/llama.tgz"; L=$H/llama/llama-server; fi
  mkdir -p "$H/model"; B=https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main
  get $B/GLM-OCR-Q8_0.gguf 45bc244a6446aff850521dc41f18bc8d7105ad5f0c2c8c28af04e7cc4f4d50b1 "$H/model/GLM-OCR-Q8_0.gguf"; get $B/mmproj-GLM-OCR-Q8_0.gguf 9c4b58e33e316ed142eb5dcb41abec3844d3e6e5dc361ffb782c3fa9d175141f "$H/model/mmproj-GLM-OCR-Q8_0.gguf"
fi
[ -n "$L" ] || { [ -x "$H/llama/llama-server" ] && L=$H/llama/llama-server; } || L=$(command -v llama-server || true)
V=; [ -n "$CLI" ] || V=--system-site-packages
rm -rf "$H/venv"; python3 -m venv $V "$H/venv" || { echo "Python venv is missing: sudo apt install python3-venv" >&2; exit 1; }
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cp -r "$S/scantotext" "$S/pyproject.toml" "$S/README.md" "$S/LICENSE" "$W/"
"$H/venv/bin/python" -m pip install -q --disable-pip-version-check "$W"
N="scan-to-text scan-to-text-gui"; [ -n "$CLI" ] && N=scan-to-text
for n in $N; do
  rm -f "$P/bin/$n"; printf '#!/bin/bash\nexport SCANTOTEXT_TESSERACT=%q TESSDATA_PREFIX=%q SCANTOTEXT_LLAMA=%q\nexec %q "$@"\n' "$T" "$D" "$L" "$H/venv/bin/$n" > "$P/bin/$n"; chmod +x "$P/bin/$n"; done
if [ -z "$CLI" ]; then
  install -Dm644 "$S/packaging/$A.svg" "$P/share/icons/hicolor/scalable/apps/$A.svg"; install -Dm644 "$S/packaging/$A.metainfo.xml" "$P/share/metainfo/$A.metainfo.xml"; mkdir -p "$P/share/applications"
  sed "s#^Exec=scan-to-text-gui#Exec=\"$P/bin/scan-to-text-gui\"#" "$S/packaging/$A.desktop" > "$P/share/applications/$A.desktop"
fi
"$P/bin/scan-to-text" --version >/dev/null; echo "Installed: $P/bin/scan-to-text${CLI:+ (command line only)}"
[ -z "$MOD" ] || echo "Local model folder: $H/model"
case :$PATH: in *:"$P/bin":*);; *) echo "Add $P/bin to PATH to run it by name.";; esac
