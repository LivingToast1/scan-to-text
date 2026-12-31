"""Optional language data, installed only at the reader's request."""
import hashlib
import os
import re
import subprocess
import tempfile
import urllib.request
from functools import lru_cache
from pathlib import Path

PACKS = {
    'cop': ('https://raw.githubusercontent.com/Shreeshrii/tessdata_coptic/192d3199323afc34c66504c34ada837508a9ed07/cop.traineddata',
            'a7e623a7efcda22aab7710b86ae395a7557bd6effd483075509719f29c2f9adc'),
    'cu': ('https://github.com/slavonic/church-slavonic-ocr/releases/download/v1.0/cu.traineddata',
           '1cdd6bd0730cc60635ff7aaf9eccce3473101caa577dba2be69358ffb5a66143'),
    'Ethiopic': ('https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/script/Ethiopic.traineddata',
                 '4856c53285f9dd28dd130228316cdd506a5172505c99f367d63d84e6467c15f4'),
}


def folder():
    if os.environ.get('SCANTOTEXT_HARFBUZZ') and os.environ.get('TESSDATA_PREFIX'):
        return Path(os.environ['TESSDATA_PREFIX'])
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'scan-to-text/languages'


def installed():
    return {code for code in PACKS if (folder() / (code + '.traineddata')).is_file()}


def install(code, cancel=None):
    url, expected = PACKS[code]
    root = folder()
    root.mkdir(parents=True, exist_ok=True)
    dest = root / (code + '.traineddata')
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=root) as td:
        tmp = Path(td) / 'model.part'
        with urllib.request.urlopen(url, timeout=45) as r, tmp.open('wb') as f:
            while data := r.read(65536):
                if cancel and cancel.is_set():
                    from .pipeline import Cancelled
                    raise Cancelled()
                if f.tell() + len(data) > 16000000:
                    raise ValueError('Unexpected language file size')
                f.write(data)
                digest.update(data)
        if digest.hexdigest() != expected:
            raise ValueError('The language download failed verification.')
        tmp.replace(dest)
    return code


@lru_cache(maxsize=4)
def default_dir(tess):
    from .source import ScanError
    output = subprocess.check_output([tess, '--list-langs'], text=True, stderr=subprocess.STDOUT)
    match = re.search(
        r'(?m)^[ \t]*List of available languages in[ \t]+(?:"([^"\r\n]+)"|(/[^\r\n]*?))[ \t]+\(\d+\):?\s*$',
        output)
    if not match:
        raise ScanError('Cannot locate Tesseract language data. Set TESSDATA_PREFIX to the tessdata directory.')
    return Path(match[1] or match[2])


@lru_cache(maxsize=8)
def overlay(base, extra, codes):
    # Never write to the system-wide tessdata directory. A child process sees
    # an independent view of the bundled models and installed user packs.
    tmp = tempfile.TemporaryDirectory(prefix='stt-langs-')
    for file in base.glob('*.traineddata'):
        if file.stem not in codes:
            (Path(tmp.name) / file.name).symlink_to(file.resolve())
    for code in codes:
        file = extra / (code + '.traineddata')
        (Path(tmp.name) / file.name).symlink_to(file.resolve())
    return tmp


def options(tess, lang):
    if not PACKS.keys() & set(lang.split('+')):
        return []
    codes = installed()
    if not codes:
        return []
    base = Path(os.environ['TESSDATA_PREFIX']) if os.environ.get('TESSDATA_PREFIX') else default_dir(tess)
    if base == folder():
        return []
    view = overlay(base, folder(), tuple(sorted(codes)))
    return ['--tessdata-dir', view.name]
