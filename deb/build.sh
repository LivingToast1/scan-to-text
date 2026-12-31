#!/bin/bash
# Builds dist/scan-to-text_<version>_amd64.deb for Ubuntu 24.04, Linux Mint 22, Debian 13 and later.
# Downloads are the ones listed, with their checksums, in the Flatpak manifest. Needs: python3, curl, dpkg-deb
set -e
cd "$(dirname "$0")/.."
app=local.scantotext.ScanToText
version=$(sed -n "s/^__version__ = '\(.*\)'/\1/p" scantotext/__init__.py)
cache=${CACHE:-$PWD/build/deb}
out=dist/scan-to-text_${version}_amd64.deb
mkdir -p "$cache" dist
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
root=$work/root
lib=$root/usr/lib/scan-to-text
doc=$root/usr/share/doc/scan-to-text
umask 022
mkdir -p "$lib/llama" "$lib/tessdata" "$doc" "$root/usr/bin" "$root/DEBIAN"

# --- parts by others: language data, two Python packages that Ubuntu lacks or has too old, llama-server
python3 - flatpak/$app.json >"$work/list" <<'P'
import json, os, sys
for m in json.load(open(sys.argv[1]))['modules']:
    for s in m['sources']:
        name = os.path.basename(s.get('url', ''))
        if name.endswith('.traineddata') or name.startswith(('fpdf2-', 'pypdfium2-', 'llama-')):
            print(s['sha256'], name, s['url'])
P
while read -r sum name url; do
  file=$cache/$name
  if ! echo "$sum  $file" | sha256sum -c >/dev/null 2>&1; then
    curl -fsSL -o "$file" "$url"
    echo "$sum  $file" | sha256sum -c --quiet
  fi
  case $name in
    *.traineddata) cp "$file" "$lib/tessdata/" ;;
    *.whl) python3 -m zipfile -e "$file" "$lib" ;;
    llama-*) mkdir "$work/llama"; tar xzf "$file" -C "$work/llama" --strip-components=1 ;;
  esac
done <"$work/list"
cp -P "$work"/llama/*.so* "$work/llama/llama-server" "$lib/llama/"

# --- the program
cp -r scantotext "$lib/"
find "$lib" -name __pycache__ -prune -exec rm -rf {} +
for pair in scan-to-text:cli scan-to-text-gui:gui; do
  cat >"$root/usr/bin/${pair%:*}" <<P
#!/usr/bin/python3 -I
import os, sys

LIB = '/usr/lib/scan-to-text'
sys.path.insert(0, LIB)
os.environ['TESSDATA_PREFIX'] = LIB + '/tessdata'
os.environ.setdefault('SCANTOTEXT_LLAMA', LIB + '/llama/llama-server')

if __name__ == '__main__':  # the worker processes load this file too
    from scantotext.${pair#*:} import main

    sys.exit(main())
P
done
ln -s scan-to-text-gui "$root/usr/bin/ScantoText"
install -Dm644 packaging/$app.desktop -t "$root/usr/share/applications"
install -Dm644 packaging/$app.metainfo.xml -t "$root/usr/share/metainfo"
install -Dm644 packaging/$app.svg -t "$root/usr/share/icons/hicolor/scalable/apps"
cp licenses/*.txt "$doc/"
cp "$work/llama/LICENSE" "$doc/llama.cpp.txt"
{ echo "Scan to Text, https://github.com/LivingToast1/scan-to-text"; echo; cat LICENSE; echo; cat licenses/README.txt; } >"$doc/copyright"

# --- package details
cat >"$root/DEBIAN/control" <<C
Package: scan-to-text
Version: $version
Architecture: amd64
Maintainer: LivingToast1 <375774000+LivingToast1@users.noreply.github.com>
Section: text
Priority: optional
Homepage: https://github.com/LivingToast1/scan-to-text
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), adwaita-icon-theme, librsvg2-common, python3-numpy (>= 1:1.26), python3-pil (>= 10), python3-fonttools, python3-defusedxml, tesseract-ocr (>= 5), libc6 (>= 2.34), libstdc++6 (>= 12), libgomp1, libssl3t64 | libssl3, libvulkan1
Description: turn scanned books and articles into text
 Reads a scanned PDF or photographs of pages on this computer and saves the
 text as PDF, OpenDocument text or plain text. Made for old books with small
 type, columns, margin notes, Latin and Greek.
C
cat >"$root/DEBIAN/postinst" <<'C'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v py3compile >/dev/null; then
  py3compile -p scan-to-text /usr/lib/scan-to-text
fi
C
cat >"$root/DEBIAN/prerm" <<'C'
#!/bin/sh
set -e
if command -v py3clean >/dev/null; then
  py3clean -p scan-to-text
else
  find /usr/lib/scan-to-text -name __pycache__ -prune -exec rm -rf {} +
fi
C
chmod -R u=rwX,go=rX "$root"
find "$root/usr" -type f -exec chmod 644 {} +
chmod 755 "$root"/usr/bin/* "$lib/llama/llama-server" "$root"/DEBIAN/p*
(cd "$root"; find usr -type f -print0 | sort -z | xargs -0 md5sum >DEBIAN/md5sums)
rm -f "$out"
dpkg-deb --root-owner-group -Zxz --build "$root" "$out" >/dev/null
echo "Built $out"
